import json
import uuid

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from backend.config import settings
from backend.database import as_json, change_status, execute, fetch_all, fetch_one
from backend.processor import clean_text_list, count_phrase, readable_parts, word_count

SCORE_LIMITS = {
    "relevance_score": 20,
    "completeness_score": 15,
    "readability_score": 15,
    "structure_score": 15,
    "keyword_score": 15,
    "editorial_score": 10,
    "seo_score": 10,
}

# The agent may ask for tools at most this many times before it must answer.
MAX_TOOL_ROUNDS = 5
MAX_EXTRA_KEYWORDS = 3

SYSTEM_PROMPT = """
You are a professional content editor and SEO evaluator.
Evaluate only the article text you are given. Do not assume missing sections exist.
You have two tools. You must use them for every number and must never count words or keywords yourself.
1. Call count_words once.
2. Call keyword_stats for the primary keyword and for every secondary keyword.
3. You may also propose up to 3 extra keywords the article should target. Check each one with keyword_stats and list them in suggested_keywords.
Use the tool results to judge keyword relevance, placement and length.
Do not reward unnecessary keyword repetition. Natural use is better than stuffing.
The writer's categories and tags have priority.
Suggest replacement tags only when you are highly confident the supplied tags do not fit the article.
When you suggest tags, set tag_confidence to high and explain the reason. Otherwise set tag_confidence to low and leave suggested_tags empty.
Score each category inside its maximum:
1. Content relevance and search intent: 20
2. Content depth and completeness: 15
3. Readability and clarity: 15
4. Content structure: 15
5. Keyword relevance and placement: 15
6. Grammar and editorial quality: 10
7. SEO and metadata compliance: 10
Give practical strengths, issues, and improvement suggestions.
""".strip()


class EvaluationResult(BaseModel):
    relevance_score: int = Field(ge=0, le=20)
    completeness_score: int = Field(ge=0, le=15)
    readability_score: int = Field(ge=0, le=15)
    structure_score: int = Field(ge=0, le=15)
    keyword_score: int = Field(ge=0, le=15)
    editorial_score: int = Field(ge=0, le=10)
    seo_score: int = Field(ge=0, le=10)
    strengths: list[str]
    issues: list[str]
    suggestions: list[str]
    keyword_analysis: str
    evaluation_summary: str
    suggested_tags: list[str] = []
    tag_confidence: str = "low"
    tag_reason: str = ""
    suggested_keywords: list[str] = []


def check_scores(result):
    scores = {}
    for name, limit in SCORE_LIMITS.items():
        value = getattr(result, name)
        if value < 0 or value > limit:
            raise ValueError(name + " must be between 0 and " + str(limit))
        scores[name] = value
    return scores, sum(scores.values())


def usable_tag_suggestion(result):
    confidence = (result.tag_confidence or "").strip().lower()
    reason = (result.tag_reason or "").strip()
    tags = clean_text_list(result.suggested_tags)
    if confidence == "high" and reason and tags:
        return tags, "high", reason
    return [], "low", ""


def build_packet(article, revision, site):
    requirements = article["seo_requirements"] or {}
    html_content = revision["processed_html"] or ""
    min_words = int(requirements.get("min_word_count") or 0)
    # "text" is what the model reads. The tools use the other fields.
    # Word and keyword counts are not sent: the model has to ask the tools.
    text = "\n".join([
        "Title: " + article["article_title"],
        "Primary keyword: " + article["primary_keyword"],
        "Secondary keywords: " + ", ".join(article["secondary_keywords"] or []),
        "Minimum word count: " + str(min_words),
        "Additional SEO instructions: " + str(requirements.get("instructions", "")),
        "Categories: " + ", ".join(article["categories"] or []),
        "Tags: " + ", ".join(article["tags"] or []),
        "Website SEO guidelines: " + (site["seo_guidelines"] or ""),
        "Article HTML:",
        html_content,
    ])
    return {
        "text": text,
        "html": html_content,
        "title": article["article_title"],
        "min_word_count": min_words,
    }


# Tool input schemas. They tell the model which arguments each tool takes.
class CountWordsInput(BaseModel):
    """count_words needs no arguments."""


class KeywordStatsInput(BaseModel):
    keyword: str = Field(description="The keyword or phrase to look for in the article")


def make_tool_functions(packet):
    """Build the two tool functions for one article.

    The article text is bound here by the inner functions, so the model
    only has to pass the keyword.
    """
    parsed = readable_parts(packet["html"])
    full_text = " ".join(parsed.parts)
    total_words = word_count(full_text)
    # The introduction is the first paragraph that is not a heading.
    paragraphs = [part for part in parsed.parts if part not in parsed.headings]
    introduction = paragraphs[0] if paragraphs else ""

    def count_words():
        minimum = packet["min_word_count"]
        return {
            "word_count": total_words,
            "minimum": minimum,
            "meets_minimum": total_words >= minimum,
        }

    def keyword_stats(keyword):
        needle = keyword.strip().lower()
        count = count_phrase(full_text, keyword)
        density = 0
        if total_words:
            density = round(count * 100 / total_words, 2)
        # An empty keyword is never "found" in the title, introduction or headings.
        return {
            "keyword": keyword.strip(),
            "count": count,
            "density_percent": density,
            "in_title": needle != "" and needle in packet["title"].lower(),
            "in_introduction": needle != "" and needle in introduction.lower(),
            "in_headings": needle != "" and any(needle in heading.lower() for heading in parsed.headings),
        }

    return count_words, keyword_stats


def make_tools(packet):
    count_words, keyword_stats = make_tool_functions(packet)
    return [
        StructuredTool.from_function(
            func=count_words,
            name="count_words",
            description="Get the total word count of the article and whether the minimum word count is met.",
            args_schema=CountWordsInput,
        ),
        StructuredTool.from_function(
            func=keyword_stats,
            name="keyword_stats",
            description=(
                "Get how many times a keyword appears in the article, its density in percent, "
                "and whether it is in the title, the introduction and the headings."
            ),
            args_schema=KeywordStatsInput,
        ),
    ]


def run_tool_call(tools_by_name, call):
    # A failed tool call goes back to the model as text, so it can try again.
    tool = tools_by_name.get(call["name"])
    if tool is None:
        content = "Error: there is no tool named " + call["name"]
    else:
        try:
            content = json.dumps(tool.invoke(call["args"]))
        except Exception as exc:
            content = "Error: " + str(exc)
    return ToolMessage(content=content, tool_call_id=call["id"])


def run_tool_loop(model, packet):
    """Let the model call the tools, then ask for the final structured result."""
    tools = make_tools(packet)
    tools_by_name = {tool.name: tool for tool in tools}
    model_with_tools = model.bind_tools(tools)
    messages = [SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=packet["text"])]
    for _ in range(MAX_TOOL_ROUNDS):
        reply = model_with_tools.invoke(messages)
        messages.append(reply)
        if not reply.tool_calls:
            break
        for call in reply.tool_calls:
            messages.append(run_tool_call(tools_by_name, call))
    # The last step uses the whole conversation, including the tool results.
    messages.append(HumanMessage(content="Now write the final evaluation using the tool results above."))
    return model.with_structured_output(EvaluationResult).invoke(messages)


def run_chain(packet):
    # Imported here so the tests do not need the OpenAI package to be set up.
    from langchain_openai import ChatOpenAI

    model = ChatOpenAI(
        model=settings.openai_model,
        api_key=settings.openai_api_key,
        temperature=0,
    )
    return run_tool_loop(model, packet)


def call_model(packet):
    last_error = None
    for _ in range(2):
        try:
            result = run_chain(packet)
            if not isinstance(result, EvaluationResult):
                result = EvaluationResult.model_validate(result)
            scores, total = check_scores(result)
            return result, scores, total
        except Exception as exc:
            last_error = exc
    raise RuntimeError(str(last_error))


def keyword_analysis_text(result):
    # No new database column: suggested keywords are added to the existing text.
    text = result.keyword_analysis
    extra = clean_text_list(result.suggested_keywords)[:MAX_EXTRA_KEYWORDS]
    if extra:
        text += "\nSuggested extra keywords: " + ", ".join(extra)
    return text


def latest_success(article_id, revision_id):
    return fetch_one(
        """
        SELECT * FROM evaluation_results
        WHERE article_id = %s AND revision_id = %s AND error_message IS NULL
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (article_id, revision_id),
    )


def save_evaluation(article, revision, result, scores, total, error_message=None):
    tags, confidence, reason = ([], "low", "")
    strengths = []
    issues = []
    suggestions = []
    keyword_analysis = ""
    summary = ""
    if result is not None:
        tags, confidence, reason = usable_tag_suggestion(result)
        strengths = result.strengths
        issues = result.issues
        suggestions = result.suggestions
        keyword_analysis = keyword_analysis_text(result)
        summary = result.evaluation_summary
    evaluation_id = uuid.uuid4()
    execute(
        """
        INSERT INTO evaluation_results (
            id, article_id, revision_id, overall_score, individual_category_scores,
            strengths, issues, suggestions, keyword_analysis, evaluation_summary,
            suggested_tags, tag_confidence, tag_reason, model_name, error_message
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            evaluation_id,
            article["id"],
            revision["id"],
            total,
            as_json(scores) if scores else None,
            as_json(strengths),
            as_json(issues),
            as_json(suggestions),
            keyword_analysis,
            summary,
            as_json(tags),
            confidence,
            reason,
            settings.openai_model,
            error_message,
        ),
    )
    return fetch_one("SELECT * FROM evaluation_results WHERE id = %s", (evaluation_id,))


def apply_decision(article, total):
    if article["overall_status"] != "processing":
        return
    change_status(article["id"], "evaluation_completed", None)
    if total >= 80:
        change_status(article["id"], "approved", None)
    else:
        change_status(article["id"], "revision_required", None)


def evaluate_article(article, revision, site, force=False):
    if not force:
        existing = latest_success(article["id"], revision["id"])
        if existing:
            apply_decision(article, existing["overall_score"])
            return existing, False
    packet = build_packet(article, revision, site)
    try:
        result, scores, total = call_model(packet)
    except Exception as exc:
        save_evaluation(article, revision, None, None, None, str(exc))
        if article["overall_status"] == "processing":
            change_status(article["id"], "failed", "evaluation")
        raise ValueError("Evaluation failed. You can try again.")
    saved = save_evaluation(article, revision, result, scores, total)
    apply_decision(article, total)
    return saved, True


def list_evaluations(article_id):
    return fetch_all(
        """
        SELECT * FROM evaluation_results
        WHERE article_id = %s
        ORDER BY created_at
        """,
        (article_id,),
    )


def get_evaluation(evaluation_id):
    return fetch_one("SELECT * FROM evaluation_results WHERE id = %s", (evaluation_id,))
