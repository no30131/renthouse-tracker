"""全新資料庫從頭跑 alembic upgrade head 不能失敗。

部署端（VPS）每次啟動都會先跑 migration，資料庫是空的；同一個欄位被兩支 migration
各加一次，在空資料庫上會直接 DuplicateColumn，整批 rollback，後端起不來。
這裡不連資料庫，而是照 revision 順序讀每支 upgrade() 的 op 呼叫，模擬每張表的欄位變化。
"""

import ast
import re
from pathlib import Path

VERSIONS_DIR = Path(__file__).resolve().parent.parent / "alembic" / "versions"
_RENAME_COLUMN = re.compile(
    r"ALTER\s+TABLE\s+(\w+)\s+RENAME\s+COLUMN\s+(\w+)\s+TO\s+(\w+)", re.IGNORECASE
)


def _str_const(node) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _column_name(node) -> str | None:
    # sa.Column('name', ...)
    if isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", None)) == "Column":
        return _str_const(node.args[0]) if node.args else None
    return None


def _load_revisions() -> dict[str | None, tuple[str, ast.FunctionDef, str]]:
    """回傳 {down_revision: (revision, upgrade 函式, 檔名)}。"""
    by_parent: dict = {}
    for path in sorted(VERSIONS_DIR.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        meta: dict = {}
        upgrade = None
        for node in tree.body:
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                meta[node.target.id] = ast.literal_eval(node.value) if node.value else None
            elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                meta[node.targets[0].id] = ast.literal_eval(node.value)
            elif isinstance(node, ast.FunctionDef) and node.name == "upgrade":
                upgrade = node
        assert upgrade is not None, f"{path.name} 沒有 upgrade()"
        parent = meta.get("down_revision")
        assert parent not in by_parent, f"{path.name} 和 {by_parent.get(parent, ('',None,''))[2]} 接在同一個 revision 後面（分岔）"
        by_parent[parent] = (meta["revision"], upgrade, path.name)
    return by_parent


def _ordered_upgrades():
    by_parent = _load_revisions()
    current = None
    ordered = []
    while current in by_parent:
        revision, upgrade, name = by_parent[current]
        ordered.append((name, upgrade))
        current = revision
    assert len(ordered) == len(by_parent), "有 migration 沒接上主線"
    return ordered


def _op_calls(func: ast.FunctionDef):
    for node in ast.walk(func):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "op"
        ):
            yield node.func.attr, node


def _apply(tables: dict[str, set[str]], name: str, op_name: str, call: ast.Call) -> None:
    args = call.args
    if op_name == "create_table":
        table = _str_const(args[0])
        assert table not in tables, f"{name}：資料表 {table} 已存在"
        tables[table] = {c for c in map(_column_name, args[1:]) if c}
    elif op_name == "drop_table":
        table = _str_const(args[0])
        assert table in tables, f"{name}：資料表 {table} 不存在"
        del tables[table]
    elif op_name == "add_column":
        table, column = _str_const(args[0]), _column_name(args[1])
        assert table in tables, f"{name}：資料表 {table} 不存在"
        assert column not in tables[table], f"{name}：{table}.{column} 已存在，全新資料庫會 DuplicateColumn"
        tables[table].add(column)
    elif op_name == "drop_column":
        table, column = _str_const(args[0]), _str_const(args[1])
        assert column in tables.get(table, set()), f"{name}：{table}.{column} 不存在，無法刪除"
        tables[table].discard(column)
    elif op_name == "execute":
        sql = _str_const(args[0]) or ""
        for table, old, new in _RENAME_COLUMN.findall(sql):
            assert old in tables.get(table, set()), f"{name}：{table}.{old} 不存在，無法改名"
            tables[table].discard(old)
            tables[table].add(new)


def test_upgrade_chain_runs_on_empty_database():
    tables: dict[str, set[str]] = {}
    for name, upgrade in _ordered_upgrades():
        for op_name, call in _op_calls(upgrade):
            _apply(tables, name, op_name, call)

    assert "houses" in tables and "users" in tables
