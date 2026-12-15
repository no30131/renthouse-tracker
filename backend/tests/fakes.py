"""不連資料庫的最小 Session 替身：只實作被測程式實際用到的方法。"""

from types import SimpleNamespace

from geoalchemy2.shape import from_shape
from shapely.geometry import Point


def point(lng: float, lat: float):
    return from_shape(Point(lng, lat), srid=4326)


class CallCounter:
    """記錄呼叫參數並回傳預設結果的 async 替身。"""

    def __init__(self, result=None):
        self.calls: list[tuple] = []
        self.result = result

    async def __call__(self, *args, **kwargs):
        self.calls.append(args)
        return self.result(*args) if callable(self.result) else self.result


class _Query:
    def __init__(self, rows: list):
        self._rows = rows
        self._conds: list = []

    def filter(self, *conds):
        self._conds.extend(conds)
        return self

    def _match(self, row) -> bool:
        for cond in self._conds:
            key = getattr(cond.left, "key", None)
            value = getattr(cond.right, "value", None)
            if key is not None and getattr(row, key, None) != value:
                return False
        return True

    def order_by(self, *exprs):
        # 只支援 Model.col / Model.col.desc()：依欄位排序，後面的條件先排（穩定排序）
        for expr in reversed(exprs):
            column = getattr(expr, "element", expr)
            desc = getattr(getattr(expr, "modifier", None), "__name__", "") == "desc_op"
            self._rows = sorted(self._rows, key=lambda r: getattr(r, column.key), reverse=desc)
        return self

    def limit(self, n: int):
        self._rows = self._rows[:n]
        return self

    def first(self):
        return next((r for r in self._rows if self._match(r)), None)

    def all(self):
        return [r for r in self._rows if self._match(r)]

    def delete(self):
        return 0


class FakeSession:
    def __init__(self, rows_by_model: dict | None = None):
        self.rows_by_model: dict = rows_by_model or {}
        self.added: list = []

    def query(self, model):
        return _Query(self.rows_by_model.setdefault(model, []))

    def get(self, model, pk):
        return next((r for r in self.rows_by_model.get(model, []) if r.id == pk), None)

    def add(self, obj):
        self.added.append(obj)
        self.rows_by_model.setdefault(type(obj), []).append(obj)

    def commit(self):
        pass

    def refresh(self, obj):
        pass

    def close(self):
        pass


def user(**kwargs) -> SimpleNamespace:
    defaults = dict(
        username="admin",
        wishlist=None,
        dislikes=None,
        company_label="公司",
        company_address=None,
        company_coordinates=None,
        commute_arrival_times=None,
        current_address=None,
        current_coordinates=None,
        current_district=None,
        current_commute_cache=None,
    )
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)
