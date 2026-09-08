# 🤖 API Documentation Copilot

> An AI-powered developer tool that automatically generates, verifies, and maintains API documentation directly from source code — with AST-based code understanding, LLM grounding, RAG-powered Q&A, and automated documentation staleness detection.

[![Python](https://img.shields.io/badge/Python-3.11-blue.svg)]()
[![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688.svg)]()
[![React](https://img.shields.io/badge/React-Frontend-61DAFB.svg)]()
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Database-336791.svg)]()
[![ChromaDB](https://img.shields.io/badge/ChromaDB-Vector%20Store-orange.svg)]()
[![LangGraph](https://img.shields.io/badge/LangGraph-Agentic%20Workflow-black.svg)]()

---

## 📌 Overview

Engineering teams often write code faster than they can document it.

As APIs evolve, documentation becomes outdated, parameters change, and developers are forced to read source code or interrupt teammates to understand how an API behaves.

**API Documentation Copilot** addresses this problem by treating documentation as a continuously maintained engineering artifact rather than a one-time writing task.

The system analyzes a Python codebase using **AST-based fact extraction**, generates documentation using an LLM, verifies the generated claims against the extracted source facts, and indexes the verified knowledge for grounded natural-language Q&A.

It can also detect API signature changes and flag stale documentation during the development workflow.

---

## 🎯 Problem Statement

Traditional API documentation workflows suffer from three major problems:

- Documentation is written manually and often becomes outdated.
- LLM-based documentation generators can hallucinate parameters, types, defaults, and behavior.
- Developers have no reliable mechanism to detect documentation drift when APIs change.

The goal of API Documentation Copilot is to build a trustworthy documentation layer that stays synchronized with the underlying codebase.

---

## 💡 Core Idea

Instead of allowing an LLM to directly "read" source code and generate documentation, the system introduces a structured grounding pipeline:

```text
             ┌───────────────────┐
             │   Source Code     │
             │    Repository     │
             └─────────┬─────────┘
                       │
                       ▼
             ┌───────────────────┐
             │   AST Parsing     │
             │   tree-sitter     │
             └─────────┬─────────┘
                       │
                       ▼
             ┌───────────────────┐
             │ Structured Facts  │
             │                   │
             │ • Function name   │
             │ • Parameters      │
             │ • Types           │
             │ • Defaults        │
             │ • Return type     │
             │ • Docstrings      │
             └─────────┬─────────┘
                       │
                       ▼
             ┌───────────────────┐
             │ Grounded LLM      │
             │ Documentation     │
             │ Generation        │
             └─────────┬─────────┘
                       │
                       ▼
             ┌───────────────────┐
             │ Critic /          │
             │ Verification      │
             └─────────┬─────────┘
                       │
                ┌──────┴──────┐
                │             │
             Verified       Flagged
                │             │
                ▼             ▼
          Publish + RAG    Human Review
