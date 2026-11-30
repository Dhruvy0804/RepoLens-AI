"""
Central configuration using pydantic-settings.
All values come from environment variables or .env file.
"""
from pathlib import Path
from typing import List
from pydantic_settings import BaseSettings
from pydantic import Field


class Settings(BaseSettings):
    # LLM
    llm_provider: str = Field(default="openai", env="LLM_PROVIDER")
    llm_model: str = Field(default="gpt-4o", env="LLM_MODEL")
    llm_api_key: str = Field(default="", env="LLM_API_KEY")
    ollama_base_url: str = "http://localhost:11434"
    llm_base_url: str | None = None
    llm_timeout_seconds: float = Field(default=180, gt=0)
    llm_max_tokens: int = Field(default=800, ge=128)
    context_max_chars: int = Field(default=6000, ge=1000)
    code_sample_max_functions: int = Field(default=20, ge=1)
    code_sample_function_chars: int = Field(default=600, ge=100)
    rag_chunk_chars: int = Field(default=700, ge=100)
    rag_context_chunks: int = Field(default=4, ge=1)
    dependency_chunks: int = Field(default=3, ge=0)
    embedding_fallback_model: str = "all-MiniLM-L6-v2"
    embedding_batch_size: int = Field(default=16, ge=1)
    default_dataset_path: str = ""
    default_repo_url: str = ""
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    docker_image: str = ""
    github_api_url: str = "https://api.github.com"
    github_token: str = ""
    ci_api_token: str = ""
    failure_log_max_chars: int = Field(default=50000, ge=1000)
    change_context_max_chars: int = Field(default=6000, ge=500)
    index_cache_dir: str = "./index_cache"
    enable_index_cache: bool = True
    embedding_revision: str = ""
    enable_repository_memory: bool = True
    memory_search_limit: int = Field(default=200, ge=1, le=2000)
    memory_max_matches: int = Field(default=3, ge=1, le=10)
    memory_min_similarity: float = Field(default=0.45, gt=0, le=1)
    memory_context_chars: int = Field(default=1500, ge=200, le=6000)
    regression_max_tokens: int = Field(default=1600, ge=128)
    docker_memory: str = "512m"
    docker_cpus: float = Field(default=1.0, gt=0)

    # Embedding
    embedding_model: str = Field(default="all-MiniLM-L6-v2", env="EMBEDDING_MODEL")

    # RAG
    rag_top_k: int = Field(default=5, ge=1, le=20)

    # Storage
    database_url: str = Field(default="sqlite:///./buglocalizer.db", env="DATABASE_URL")
    enable_repository_cache: bool = False
    workspace_dir: str = Field(default="./workspaces", env="WORKSPACE_DIR")

    # Ground-truth protection: these paths are NEVER read during localization
    ground_truth_exclusions: str = Field(
        default="BUG_DATASET.md,bug_dataset.json,bug_dataset.csv,dataset,ground_truth,evaluation,corrected_patches",
        env="GROUND_TRUTH_EXCLUSIONS",
    )

    # Security
    max_repo_size_mb: int = Field(default=500, env="MAX_REPO_SIZE_MB")
    clone_timeout_seconds: int = Field(default=120, env="CLONE_TIMEOUT_SECONDS")

    # Docker verification
    enable_docker_verification: bool = Field(default=False, env="ENABLE_DOCKER_VERIFICATION")
    docker_timeout_seconds: int = Field(default=120, env="DOCKER_TIMEOUT_SECONDS")

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"

    @property
    def ground_truth_exclusion_list(self) -> List[str]:
        return [p.strip() for p in self.ground_truth_exclusions.split(",") if p.strip()]

    @property
    def workspace_path(self) -> Path:
        p = Path(self.workspace_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p


settings = Settings()
