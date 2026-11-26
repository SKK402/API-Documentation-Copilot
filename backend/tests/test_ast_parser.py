"""
Unit tests for Tree-Sitter / AST Parser module.
Covers all PRD requirements for deterministic Python code intelligence.
"""
from __future__ import annotations

import json
from app.services.ast_parser import parse_file, FunctionFact, ParameterFact


def test_typed_functions():
    """Verify fully typed function extracts annotations and return type without inventing facts."""
    source = '''
def create_invoice(customer_id: str, amount: float) -> Invoice:
    """Create a customer invoice in draft status."""
    return Invoice(customer_id=customer_id, amount=amount)
'''
    facts = parse_file("services/billing.py", source)
    assert len(facts) == 1
    fn = facts[0]

    assert fn.name == "create_invoice"
    assert fn.file_path == "services/billing.py"
    assert fn.class_name is None
    assert fn.is_method is False
    assert fn.is_async is False
    assert fn.return_type == "Invoice"
    assert fn.existing_docstring == "Create a customer invoice in draft status."
    assert fn.docstring == "Create a customer invoice in draft status."

    # Validate parameters
    params = fn.parameters
    assert len(params) == 2
    assert params[0].name == "customer_id"
    assert params[0].type_annotation == "str"
    assert params[0].default_value is None
    assert params[0].is_positional_only is False

    assert params[1].name == "amount"
    assert params[1].type_annotation == "float"
    assert params[1].default_value is None

    # Validate PRD structured JSON representation
    d = fn.to_dict()
    assert d["name"] == "create_invoice"
    assert d["return_type"] == "Invoice"
    assert d["docstring"] == "Create a customer invoice in draft status."
    assert d["parameters"][0]["name"] == "customer_id"
    assert d["parameters"][0]["type"] == "str"
    assert d["parameters"][0]["default"] is None


def test_functions_without_type_hints():
    """Verify untyped functions leave type annotations and return_type as None (never invent facts)."""
    source = """
def raw_calculate(x, y, multiplier):
    return (x + y) * multiplier
"""
    facts = parse_file("calc.py", source)
    assert len(facts) == 1
    fn = facts[0]

    assert fn.name == "raw_calculate"
    assert fn.return_type is None
    assert fn.existing_docstring is None

    params = fn.parameters
    assert len(params) == 3
    for p in params:
        assert p.type_annotation is None
        assert p.default_value is None
        assert p.is_keyword_only is False
        assert p.is_positional_only is False

    d = fn.to_dict()
    assert d["parameters"][0]["type"] is None
    assert d["parameters"][0]["default"] is None


def test_default_parameters():
    """Verify default values, positional-only (/), and keyword-only (*) parameters."""
    source = """
def connect(host="localhost", port: int = 5432, ssl: bool = True, *args, timeout: int = 30, **extra):
    pass
"""
    facts = parse_file("db.py", source)
    assert len(facts) == 1
    fn = facts[0]

    param_map = {p.name: p for p in fn.parameters}
    assert "host" in param_map
    assert param_map["host"].default_value in ('"localhost"', "'localhost'")

    assert "port" in param_map
    assert param_map["port"].type_annotation == "int"
    assert param_map["port"].default_value == "5432"

    assert "ssl" in param_map
    assert param_map["ssl"].type_annotation == "bool"
    assert param_map["ssl"].default_value == "True"

    # Keyword-only after *args
    assert "timeout" in param_map
    assert param_map["timeout"].is_keyword_only is True
    assert param_map["timeout"].default_value == "30"

    # Positional-only parameter check
    pos_source = """
def pos_demo(x: int, y: int, /, z: int = 0):
    return x + y + z
"""
    pos_facts = parse_file("pos.py", pos_source)
    assert len(pos_facts) == 1
    p_map = {p.name: p for p in pos_facts[0].parameters}
    assert p_map["x"].is_positional_only is True
    assert p_map["y"].is_positional_only is True
    assert p_map["z"].is_positional_only is False


def test_async_functions():
    """Verify async functions and decorated async functions are detected correctly."""
    source = """
async def fetch_account(account_id: str) -> dict:
    return {"id": account_id}

@retry(times=3)
async def dispatch_event(event_name: str) -> None:
    pass
"""
    facts = parse_file("async_service.py", source)
    assert len(facts) == 2

    assert facts[0].name == "fetch_account"
    assert facts[0].is_async is True
    assert facts[0].return_type == "dict"

    assert facts[1].name == "dispatch_event"
    assert facts[1].is_async is True
    assert len(facts[1].decorators) == 1
    assert "@retry" in facts[1].decorators[0]


def test_nested_functions():
    """Verify nested inner functions inside a function body are recursively extracted."""
    source = """
def outer_pipeline(data: list) -> list:
    '''Outer pipeline docstring.'''
    def inner_transform(item: dict) -> dict:
        return {"processed": item}

    return [inner_transform(d) for d in data]
"""
    facts = parse_file("pipeline.py", source)
    assert len(facts) == 2

    outer = next(f for f in facts if f.name == "outer_pipeline")
    inner = next(f for f in facts if f.name == "inner_transform")

    assert outer.return_type == "list"
    assert outer.docstring == "Outer pipeline docstring."
    assert outer.class_name is None
    assert outer.is_method is False

    assert inner.name == "inner_transform"
    assert inner.return_type == "dict"
    assert inner.is_method is False
    assert len(inner.parameters) == 1
    assert inner.parameters[0].name == "item"


def test_class_methods():
    """Verify class methods extract class_name, is_method=True, and correct annotations."""
    source = """
class UserRepository:
    def __init__(self, db_url: str):
        self.db_url = db_url

    def find_by_id(self, user_id: str) -> Optional[User]:
        return None

    @classmethod
    def create_default(cls) -> "UserRepository":
        return cls("sqlite:///:memory:")

    @staticmethod
    def hash_token(raw_token: str) -> str:
        return "hash"
"""
    facts = parse_file("repo.py", source)
    assert len(facts) == 4

    for fn in facts:
        assert fn.class_name == "UserRepository"
        assert fn.is_method is True

    init_fn = next(f for f in facts if f.name == "__init__")
    assert any(p.name == "db_url" for p in init_fn.parameters)

    find_fn = next(f for f in facts if f.name == "find_by_id")
    assert find_fn.return_type in ("Optional[User]", "Optional[User]")

    cls_fn = next(f for f in facts if f.name == "create_default")
    assert any("@classmethod" in d for d in cls_fn.decorators)

    static_fn = next(f for f in facts if f.name == "hash_token")
    assert any("@staticmethod" in d for d in static_fn.decorators)


def test_decorators():
    """Verify multiple decorators with arguments are captured cleanly."""
    source = """
@router.post("/users", response_model=UserOut)
@permission_required("admin")
@rate_limit(requests=100)
def create_user(payload: UserCreate) -> UserOut:
    return UserOut()
"""
    facts = parse_file("endpoints.py", source)
    assert len(facts) == 1
    fn = facts[0]

    assert len(fn.decorators) == 3
    assert any("router.post" in d for d in fn.decorators)
    assert any("permission_required" in d for d in fn.decorators)
    assert any("rate_limit" in d for d in fn.decorators)


def test_invalid_syntax():
    """Verify files with invalid syntax do not crash parser and handle errors gracefully."""
    source = """
def incomplete_function(x, y:
    this is completely broken syntax !!!
"""
    facts = parse_file("broken.py", source)
    assert isinstance(facts, list)
    # Parser should return empty list or partial facts without throwing unhandled exception


def test_empty_files():
    """Verify empty or whitespace/comment-only files return an empty list."""
    assert parse_file("empty.py", "") == []
    assert parse_file("empty.py", "   \n\n\t  ") == []
    assert parse_file("comments.py", "# Just a comment\n# Another line\n") == []


def test_accurate_line_numbers():
    """Verify exact 1-indexed source line numbers for start and end."""
    source = """# Line 1
# Line 2
def calculate_tax(amount: float) -> float:
    # Line 4
    rate = 0.2
    return amount * rate
# Line 7
"""
    facts = parse_file("tax.py", source)
    assert len(facts) == 1
    fn = facts[0]

    assert fn.line_start == 3
    assert fn.line_end == 6


def test_call_relationships():
    """Verify call relationships (functions called inside the body) are extracted."""
    source = """
def process_checkout(cart_id: str, payment_info: dict):
    cart = load_cart(cart_id)
    verify_inventory(cart)
    gateway.charge(payment_info)
    send_confirmation_email(cart.user_id)
"""
    facts = parse_file("checkout.py", source)
    assert len(facts) == 1
    fn = facts[0]

    calls = fn.calls
    assert "load_cart" in calls
    assert "verify_inventory" in calls
    assert any("charge" in c for c in calls)
    assert "send_confirmation_email" in calls


def test_json_representation():
    """Verify fact.to_dict() matches the exact PRD JSON example structure."""
    source = """
def create_invoice(customer_id: str, amount: float) -> Invoice:
    pass
"""
    facts = parse_file("invoicing.py", source)
    assert len(facts) == 1
    d = facts[0].to_dict()

    assert "name" in d
    assert "parameters" in d
    assert "return_type" in d
    assert "docstring" in d
    assert "line_start" in d
    assert "line_end" in d

    # Verify JSON serializability
    json_str = json.dumps(d)
    assert isinstance(json_str, str)
    parsed = json.loads(json_str)
    assert parsed["name"] == "create_invoice"
