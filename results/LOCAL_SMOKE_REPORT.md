# Measured local integration result



This is a one-case synthetic integration check, not a general benchmark or an accuracy claim for arbitrary repositories.



Experiment: 90f05922-768e-4c2c-878b-4167f0fd8497

Timestamp: 2026-10-26T20:12:17.149774+00:00

Execution status: completed

Successful method calls: 4/4


| Method | Top-1 | Top-3 | Top-5 | MRR | Latency (ms) |
| --- | --- | --- | --- | --- | --- |
| keyword | 0.0% | 100.0% | 100.0% | 0.333 | 0.4 |
| structural | 0.0% | 100.0% | 100.0% | 0.333 | 0.4 |
| llm_only | 0.0% | 0.0% | 0.0% | 0.000 | 134754.6 |
| rag_llm | 0.0% | 0.0% | 0.0% | 0.000 | 152344.9 |


## Interpretation



4 bug/approach pairs missed the correct top-1 location, including execution failures.

Paired RAG vs LLM-only: 0 RAG wins, 0 LLM-only wins, 1 ties.

A small synthetic dataset or failed model calls cannot establish general superiority; inspect failures and repeat on independent bugs.



## Observed failures



- keyword: ranking_miss; predicted app\services\order_service.py::place_order, app\services\checkout_service.py::calculate_total, app\services\discount_service.py::calculate_discount, app\services\cart_service.py::get_cart_total, app\services\checkout_service.py::apply_coupon; expected app/services/discount_service.py::calculate_discount.

- structural: ranking_miss; predicted app\services\order_service.py::place_order, app\services\checkout_service.py::calculate_total, app\services\discount_service.py::calculate_discount, app\services\cart_service.py::get_cart_total, app\services\checkout_service.py::apply_coupon; expected app/services/discount_service.py::calculate_discount.

- llm_only: ranking_miss; predicted app/services/checkout_service.py::calculate_total; expected app/services/discount_service.py::calculate_discount.

- rag_llm: ranking_miss; predicted app/services/checkout_service.py::calculate_total; expected app/services/discount_service.py::calculate_discount.



Both LLM methods returned valid repository locations but missed the known root cause. The conventional methods included it at rank three. On this one case, there is no measured top-1 benefit from RAG.



## Reproduction



From backend, use the project environment and run:



    .venv\Scripts\python scripts/run_experiment.py --dataset local_smoke_dataset.json --output ..\results\local-smoke.json



The JSON contains exact configuration, dataset/source/implementation fingerprints, actual package versions, raw model responses, prompt hashes, retrieved chunks and failures.

Model outputs and timing may vary. The source hash is enforced by the dataset.



The main app accepts user-supplied repository URLs independently of this optional evaluation fixture.

Full benchmark conclusions require independently labeled cases. Docker verification and graphical browser interaction were not exercised.