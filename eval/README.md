# Evaluation Framework (eval/)

This directory contains evaluation harnesses and benchmarks to assess the accuracy, hallucination rate, and retrieval precision of the API Documentation Copilot.

## Components
- `evaluate_docs.py`: Evaluates generated documentation against ground truth AST facts.
- `benchmark_data.json`: Curated dataset of Python function signatures and expected docstrings.

## Metrics
- **Deterministic Check Pass Rate**: Percentage of generated documentation strictly matching AST parameter signatures.
- **Hallucination / Unsupported Claim Rate**: Ratio of claims rejected by Critic agent.
- **Retrieval Precision @ K**: Citation accuracy for semantic search.
