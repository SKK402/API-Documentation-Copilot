"""
Evaluation script for testing documentation accuracy and hallucination rate.
"""
import json
from typing import Dict, Any, List


def evaluate_doc_fact_accuracy(extracted_facts: Dict[str, Any], doc_json: Dict[str, Any]) -> float:
    """
    Evaluates whether all parameters extracted by AST exist in generated doc.
    Returns accuracy score between 0.0 and 1.0.
    """
    expected_params = {p["name"] for p in extracted_facts.get("parameters", [])}
    if not expected_params:
        return 1.0

    documented_params = {p["name"] for p in doc_json.get("parameters", [])}
    matched = expected_params.intersection(documented_params)
    return len(matched) / len(expected_params)


if __name__ == "__main__":
    sample_facts = {
        "name": "calculate_tax",
        "parameters": [{"name": "amount"}, {"name": "rate"}],
        "return_type": "float",
    }
    sample_doc = {
        "function_name": "calculate_tax",
        "parameters": [{"name": "amount"}, {"name": "rate"}],
        "returns": "float",
    }
    score = evaluate_doc_fact_accuracy(sample_facts, sample_doc)
    print(f"Evaluation Accuracy Score: {score * 100:.1f}%")
