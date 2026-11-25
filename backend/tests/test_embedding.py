"""本地 Embedding 适配器测试：维度、归一化、差异性。"""
from app.adapters.embedding import get_embedding_adapter


def test_embedding_dim_and_normalization() -> None:
    adapter = get_embedding_adapter()
    vectors = adapter.embed_texts(["品牌知识检索测试", "完全无关的另一类内容 xyz"])
    assert len(vectors) == 2
    assert all(len(v) == adapter.dim for v in vectors)
    norms = [sum(x * x for x in v) ** 0.5 for v in vectors]
    assert all(abs(n - 1.0) < 1e-4 for n in norms)


def test_different_texts_produce_different_vectors() -> None:
    adapter = get_embedding_adapter()
    a, b = adapter.embed_texts(["智能任务编排功能", "今天海边天气晴朗适合冲浪"])
    diff = sum(abs(x - y) for x, y in zip(a, b, strict=True))
    assert diff > 0.01
