"""
CODEOWNERS Parser — Implements GitHub-compliant CODEOWNERS syntax parsing
and file path matching according to GitHub specifications.
"""
from __future__ import annotations

import fnmatch
import os
import re
from dataclasses import dataclass, field
from typing import List, Optional, Tuple


@dataclass
class CodeownersRule:
    """Represents a single rule in a CODEOWNERS file."""
    pattern: str
    owners: List[str] = field(default_factory=list)
    line_number: int = 0

    def matches(self, file_path: str) -> bool:
        """
        Determines whether the given file_path matches this rule's pattern.
        Adheres to GitHub CODEOWNERS pattern matching semantics:
        - Leading slash anchors to repository root.
        - Trailing slash matches any file inside directory and its subdirectories.
        - Wildcard '*' matches characters within a path segment.
        - '**' matches across path segments.
        """
        norm_path = file_path.replace("\\", "/").strip("/")
        pat = self.pattern.strip()

        if not pat or pat.startswith("#"):
            return False

        # If pattern starts with '/', anchor to root
        anchored_start = pat.startswith("/")
        pat_clean = pat.lstrip("/")

        # If pattern ends with '/', matches everything in that directory
        if pat_clean.endswith("/"):
            dir_pat = pat_clean.rstrip("/")
            if norm_path == dir_pat or norm_path.startswith(dir_pat + "/"):
                return True
            if fnmatch.fnmatch(norm_path, dir_pat + "/*"):
                return True
            # Also support nested matching if not anchored
            if not anchored_start and f"/{dir_pat}/" in f"/{norm_path}/":
                return True
            return False

        # Directory exact or recursive match
        if "/" in pat_clean:
            if anchored_start:
                return fnmatch.fnmatch(norm_path, pat_clean)
            else:
                return fnmatch.fnmatch(norm_path, pat_clean) or fnmatch.fnmatch(norm_path, f"*/{pat_clean}")

        # Simple file pattern (e.g. *.py or README.md)
        filename = os.path.basename(norm_path)
        if fnmatch.fnmatch(filename, pat_clean):
            return True
        return fnmatch.fnmatch(norm_path, pat_clean)


class CodeownersParser:
    """
    Parses CODEOWNERS files and computes owner assignments for file paths.
    In GitHub CODEOWNERS, rules are evaluated in order; the last matching pattern takes precedence.
    """

    def __init__(self, content: Optional[str] = None):
        self.rules: List[CodeownersRule] = []
        if content:
            self.parse(content)

    def parse(self, content: str) -> List[CodeownersRule]:
        """Parses lines of CODEOWNERS text into a list of CodeownersRule."""
        self.rules = []
        for line_no, raw_line in enumerate(content.splitlines(), start=1):
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue

            parts = line.split()
            pattern = parts[0]
            owners = parts[1:]
            self.rules.append(CodeownersRule(pattern=pattern, owners=owners, line_number=line_no))
        return self.rules

    def find_owners(self, file_path: str) -> List[str]:
        """
        Finds the matching owners for the given file path.
        GitHub rules evaluate top-to-bottom; the last matching rule wins.
        """
        matching_owners: List[str] = []
        for rule in self.rules:
            if rule.matches(file_path):
                matching_owners = rule.owners
        return matching_owners

    def find_all_matching_rules(self, file_path: str) -> List[CodeownersRule]:
        """Returns all rules that match the file path."""
        return [rule for rule in self.rules if rule.matches(file_path)]
