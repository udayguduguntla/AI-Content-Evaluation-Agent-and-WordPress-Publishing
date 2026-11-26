from types import SimpleNamespace

from langchain_core.messages import AIMessage

from backend.evaluator import (
    EvaluationResult,
    keyword_analysis_text,
    make_tool_functions,
    run_tool_loop,
)

# 17 words: 3 in the h1, 7 + 3 in the paragraphs, 4 in the h2.
ARTICLE_HTML = (
    "<h1>AI automation guide</h1>"
    "<p>This guide explains AI automation for writers.</p>"
    "<h2>Why writers use tools</h2>"
    "<p>Tools save time.</p>"
)


def make_packet(html=ARTICLE_HTML, min_word_count=10):
    return {
        "text": "Title: AI automation guide",
        "html": html,
        "title": "AI automation guide",
        "min_word_count": min_word_count,
    }


def make_result(**changes):
    values = dict(
        relevance_score=16,
        completeness_score=12,
        readability_score=12,
        structure_score=12,
        keyword_score=12,
        editorial_score=8,
        seo_score=10,
        strengths=["Clear explanation"],
        issues=["Add an example"],
        suggestions=["Add a short example"],
        keyword_analysis="The keyword is used naturally.",
        evaluation_summary="Checked against the supplied article",
    )
    values.update(changes)
    return EvaluationResult(**values)


def test_count_words_meets_minimum():
    count_words, _ = make_tool_functions(make_packet(min_word_count=10))
    assert count_words() == {"word_count": 17, "minimum": 10, "meets_minimum": True}


def test_count_words_below_minimum():
    count_words, _ = make_tool_functions(make_packet(min_word_count=50))
    assert count_words()["word_count"] == 17
    assert count_words()["meets_minimum"] is False


def test_keyword_stats_for_primary_keyword():
    _, keyword_stats = make_tool_functions(make_packet())
    stats = keyword_stats("AI automation")
    assert stats["count"] == 2
    assert stats["density_percent"] == 11.76
    assert stats["in_title"] is True
    assert stats["in_introduction"] is True
    assert stats["in_headings"] is True


def test_keyword_stats_placement_is_checked_separately():
    _, keyword_stats = make_tool_functions(make_packet())
    stats = keyword_stats("Tools")
    assert stats["count"] == 2
    assert stats["in_title"] is False
    assert stats["in_introduction"] is False
    assert stats["in_headings"] is True


def test_keyword_stats_missing_and_empty_keyword():
    _, keyword_stats = make_tool_functions(make_packet())
    missing = keyword_stats("podcast")
    assert missing["count"] == 0
    assert missing["density_percent"] == 0
    assert missing["in_headings"] is False
    empty = keyword_stats("  ")
    assert empty["count"] == 0
    assert empty["in_title"] is False


def test_tools_handle_an_empty_article():
    count_words, keyword_stats = make_tool_functions(make_packet(html=""))
    assert count_words()["word_count"] == 0
    assert keyword_stats("AI automation")["density_percent"] == 0


def test_suggested_keywords_are_added_to_keyword_analysis():
    plain = make_result()
    assert keyword_analysis_text(plain) == "The keyword is used naturally."
    extra = make_result(suggested_keywords=["ai writing tools", "content workflow"])
    assert keyword_analysis_text(extra).endswith("Suggested extra keywords: ai writing tools, content workflow")


def test_tool_loop_runs_tools_then_returns_final_answer():
    asked_for_tools = AIMessage(content="", tool_calls=[
        {"name": "count_words", "args": {}, "id": "call_1"},
        {"name": "keyword_stats", "args": {"keyword": "AI automation"}, "id": "call_2"},
    ])
    done = AIMessage(content="I have the numbers.")

    class FakeModel:
        """Stands in for ChatOpenAI: first asks for tools, then stops asking."""

        def __init__(self):
            self.replies = [asked_for_tools, done]
            self.seen = []
            self.final_messages = None

        def bind_tools(self, tools):
            self.tool_names = [tool.name for tool in tools]
            return self

        def invoke(self, messages):
            self.seen.append(list(messages))
            return self.replies.pop(0)

        def with_structured_output(self, schema):
            def invoke(messages):
                self.final_messages = list(messages)
                return make_result(suggested_keywords=["ai writing tools"])
            return SimpleNamespace(invoke=invoke)

    model = FakeModel()
    result = run_tool_loop(model, make_packet())

    assert model.tool_names == ["count_words", "keyword_stats"]
    assert len(model.seen) == 2
    # The second model call already contains both tool results.
    tool_results = [m for m in model.seen[1] if m.type == "tool"]
    assert [m.tool_call_id for m in tool_results] == ["call_1", "call_2"]
    assert '"word_count": 17' in tool_results[0].content
    assert '"count": 2' in tool_results[1].content
    # The final structured call gets the whole conversation.
    assert len([m for m in model.final_messages if m.type == "tool"]) == 2
    assert isinstance(result, EvaluationResult)
    assert result.suggested_keywords == ["ai writing tools"]
