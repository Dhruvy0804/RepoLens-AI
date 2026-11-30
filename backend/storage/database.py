"""
SQLite-backed experiment storage.
Stores every analysis and experiment for reproducibility and later evaluation.
"""
from __future__ import annotations
import json
import logging
from datetime import datetime, timezone
from typing import List, Optional, Generator

from sqlalchemy import (
    create_engine, Column, String, Text, DateTime, Float, Boolean,
    Integer, JSON, func
)
from sqlalchemy.orm import declarative_base, Session, sessionmaker

from config.settings import settings

logger = logging.getLogger(__name__)

Base = declarative_base()
engine = create_engine(settings.database_url, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)


class AnalysisRow(Base):
    __tablename__ = "analyses"

    id = Column(String, primary_key=True)
    repo_url = Column(String, nullable=False)
    commit_hash = Column(String)
    detected_language = Column(String)
    issue_description = Column(Text)
    status = Column(String)
    timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    # Full result stored as JSON
    result_json = Column(Text)


class ExperimentRunRow(Base):
    __tablename__ = "experiment_runs"
    id = Column(String, primary_key=True)
    timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    result_json = Column(Text, nullable=False)


class ExperimentRow(Base):
    __tablename__ = "experiments"

    id = Column(String, primary_key=True)
    bug_id = Column(String, nullable=False)
    repository_url = Column(String)
    commit_hash = Column(String)
    approach = Column(String)
    model = Column(String)
    embedding_model = Column(String)
    prompt_version = Column(String)
    rag_top_k = Column(Integer)
    latency_ms = Column(Float)
    token_usage = Column(JSON)
    predictions_json = Column(Text)
    retrieved_chunks_json = Column(Text)
    timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    error = Column(Text, nullable=True)


class FixRow(Base):
    __tablename__ = "fixes"

    id = Column(String, primary_key=True)
    analysis_id = Column(String)
    bug_id = Column(String)
    predicted_file = Column(String)
    predicted_function = Column(String)
    generated_patch = Column(Text)
    verification_status = Column(String)
    tests_before_json = Column(Text)
    tests_after_json = Column(Text)
    timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc))


def init_db() -> None:
    """Create all tables if they don't exist."""
    Base.metadata.create_all(bind=engine)
    logger.info("Database initialized: %s", settings.database_url)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency: yields a database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class Database:
    """High-level database operations."""

    def __init__(self, db: Session):
        self.db = db

    def memory_candidates(self, repo_key: str, limit: int) -> List[dict]:
        rows = (self.db.query(AnalysisRow)
                .filter(func.lower(AnalysisRow.repo_url).in_([repo_key, repo_key + ".git", repo_key + "/"]),
                        AnalysisRow.status.in_(["completed", "partial"]))
                .order_by(AnalysisRow.timestamp.desc()).limit(limit).all())
        results = []
        for row in rows:
            try:
                value = json.loads(row.result_json or "{}")
                if value.get("primary_predictions") and not value.get("memory", {}).get("reused"):
                    results.append(value)
            except (ValueError, TypeError):
                logger.warning("Skipping unreadable memory %s", row.id)
        return results

    def memory_evaluation(self, limit: int) -> dict:
        from evaluation.memory_metrics import summarize_memory_usage
        rows = self.db.query(AnalysisRow).order_by(AnalysisRow.timestamp.desc()).limit(limit).all()
        analyses = []
        for row in rows:
            try:
                analyses.append(json.loads(row.result_json or "{}"))
            except (ValueError, TypeError):
                continue
        return {**summarize_memory_usage(analyses, self.get_analysis), "history_limit": limit}

    def save_experiment_run(self, result: dict) -> None:
        row = self.db.get(ExperimentRunRow, result["experiment_id"])
        if row is None:
            row = ExperimentRunRow(id=result["experiment_id"])
            self.db.add(row)
        row.result_json = json.dumps(result)
        self.db.commit()

    def get_experiment_run(self, experiment_id: Optional[str] = None) -> Optional[dict]:
        row = (self.db.get(ExperimentRunRow, experiment_id) if experiment_id else
               self.db.query(ExperimentRunRow).order_by(ExperimentRunRow.timestamp.desc()).first())
        return json.loads(row.result_json) if row else None

    def observability(self, limit=50) -> dict:
        rows = self.db.query(AnalysisRow).order_by(AnalysisRow.timestamp.desc()).limit(limit).all()
        stages, recent = {}, []
        totals = {"duration_ms": 0, "tokens": 0, "reused_chunks": 0, "embedded_chunks": 0}
        for row in rows:
            value = json.loads(row.result_json or "{}")
            trace = value.get("telemetry", {})
            if not trace:
                continue
            cache = trace.get("index_cache", {})
            item = {
                "analysis_id": row.id, "repo_url": row.repo_url, "status": row.status,
                "duration_ms": trace.get("duration_ms", 0), "tokens": trace.get("total_llm_tokens", 0),
                "reused_chunks": cache.get("reused_chunks", 0), "embedded_chunks": cache.get("embedded_chunks", 0),
            }
            recent.append(item)
            for key in totals:
                totals[key] += item.get(key, 0)
            for span in trace.get("stages", []):
                stage = stages.setdefault(span["stage"], {"count": 0, "errors": 0, "duration_ms": 0})
                stage["count"] += 1
                stage["errors"] += span["status"] not in ("completed", "SUCCESS")
                stage["duration_ms"] += span["duration_ms"]
        return {
            "analyses": len(recent), "failed_analyses": sum(r["status"] == "failed" for r in recent),
            "total_tokens": totals["tokens"], "reused_chunks": totals["reused_chunks"],
            "embedded_chunks": totals["embedded_chunks"],
            "average_duration_ms": totals["duration_ms"] / len(recent) if recent else None,
            "stages": [{"stage": name, "runs": v["count"], "errors": v["errors"],
                        "average_duration_ms": v["duration_ms"] / v["count"]} for name, v in stages.items()],
            "recent": recent,
            "scope": "Most recent saved analyses; CPU and RSS exclude external model servers and GPUs.",
        }

    def save_analysis(self, analysis_id: str, result_dict: dict) -> None:
        """Save or update a complete analysis result."""
        existing = self.db.query(AnalysisRow).filter_by(id=analysis_id).first()
        if existing:
            existing.result_json = json.dumps(result_dict)
            existing.status = result_dict.get("status", "completed")
        else:
            row = AnalysisRow(
                id=analysis_id,
                repo_url=result_dict.get("repo_url", ""),
                commit_hash=result_dict.get("commit_hash", ""),
                detected_language=result_dict.get("detected_language", ""),
                issue_description=result_dict.get("issue_description", ""),
                status=result_dict.get("status", "completed"),
                result_json=json.dumps(result_dict),
            )
            self.db.add(row)
        self.db.commit()

    def get_analysis(self, analysis_id: str) -> Optional[dict]:
        """Retrieve a complete analysis result."""
        row = self.db.query(AnalysisRow).filter_by(id=analysis_id).first()
        if not row or not row.result_json:
            return None
        return json.loads(row.result_json)

    def clear_history(self) -> dict:
        """Delete saved investigations and their fixes in one transaction."""
        try:
            fixes = (self.db.query(FixRow)
                     .filter(FixRow.analysis_id.in_(self.db.query(AnalysisRow.id)))
                     .delete(synchronize_session=False))
            analyses = self.db.query(AnalysisRow).delete(synchronize_session=False)
            self.db.commit()
            return {"deleted_analyses": analyses, "deleted_fixes": fixes}
        except Exception:
            self.db.rollback()
            raise

    def list_analyses(self, limit: int = 50) -> List[dict]:
        """List recent analyses (summary only)."""
        rows = (
            self.db.query(AnalysisRow)
            .order_by(AnalysisRow.timestamp.desc())
            .limit(limit)
            .all()
        )
        results = []
        for row in rows:
            entry = {
                "id": row.id,
                "repo_url": row.repo_url,
                "commit_hash": row.commit_hash,
                "status": row.status,
                "timestamp": row.timestamp.isoformat() if row.timestamp else None,
                "issue_description": (row.issue_description or "")[:200],
            }
            # Extract top prediction from result_json if available
            if row.result_json:
                try:
                    result = json.loads(row.result_json)
                    preds = result.get("primary_predictions", [])
                    if preds:
                        top = preds[0]
                        entry["top_prediction"] = f"{top.get('file', '')} :: {top.get('function', '')}"
                    entry["verification_status"] = (
                        result.get("verification", {}) or {}
                    ).get("status", "N/A")
                except Exception:
                    pass
            results.append(entry)
        return results

    def save_experiment(self, exp_id: str, data: dict) -> None:
        """Save a localization experiment record."""
        row = ExperimentRow(
            id=exp_id,
            bug_id=data.get("bug_id", ""),
            repository_url=data.get("repository_url", ""),
            commit_hash=data.get("commit_hash", ""),
            approach=data.get("approach", ""),
            model=data.get("model"),
            embedding_model=data.get("embedding_model"),
            prompt_version=data.get("prompt_version"),
            rag_top_k=data.get("rag_top_k"),
            latency_ms=data.get("latency_ms"),
            token_usage=data.get("token_usage"),
            predictions_json=json.dumps(data.get("predictions", [])),
            retrieved_chunks_json=json.dumps(data.get("retrieved_chunks", [])),
            error=data.get("error"),
        )
        self.db.add(row)
        self.db.commit()

    def save_fix(self, fix_id: str, data: dict) -> None:
        """Save a fix and verification record."""
        row = FixRow(
            id=fix_id,
            analysis_id=data.get("analysis_id", ""),
            bug_id=data.get("bug_id", ""),
            predicted_file=data.get("predicted_file", ""),
            predicted_function=data.get("predicted_function", ""),
            generated_patch=data.get("generated_patch", ""),
            verification_status=data.get("verification_status", ""),
            tests_before_json=json.dumps(data.get("tests_before", [])),
            tests_after_json=json.dumps(data.get("tests_after", [])),
        )
        self.db.add(row)
        self.db.commit()
