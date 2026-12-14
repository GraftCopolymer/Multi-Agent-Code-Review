from pathlib import Path
from typing import Any

from code_review.parsing.context import ContextBlock, LineAnchor, ReviewContext
from code_review.prompting.templates import PromptLibrary
from code_review.review.contracts import AgentRole, ReviewConfig


def _write_prompts(directory: Path) -> None:
    (directory / "review_common.md").write_text("COMMON RULES v1", encoding="utf-8")
    (directory / "arbitration.md").write_text("ARBITRATION RULES", encoding="utf-8")
    for role in AgentRole:
        (directory / f"{role.value}.md").write_text(f"ROLE:{role.value} scope", encoding="utf-8")


def _context() -> ReviewContext:
    return ReviewContext(
        raw_input="@@ -1,2 +1,2 @@\n-x = compute(1)\n+x = compute(2)",
        anchors=(LineAnchor(path="src/app.py", side="new", line=1),),
        file_blocks=(
            ContextBlock(
                path="src/app.py",
                start_line=1,
                end_line=3,
                content="x = compute(2)\ny = 2\nz = 3",
                origin="file",
            ),
        ),
    )


def _config(**kwargs: Any) -> ReviewConfig:
    return ReviewConfig(model="test-model", **kwargs)


def test_template_uses_shared_rules_and_role_scope(tmp_path: Path) -> None:
    _write_prompts(tmp_path)
    library = PromptLibrary(tmp_path)
    context = _context()

    first = library.render(AgentRole.SECURITY, context, _config())
    again = library.render(AgentRole.SECURITY, context, _config())
    assert first.version == again.version
    assert first.messages[0].content == again.messages[0].content

    (tmp_path / "security.md").write_text("ROLE:security scope v2", encoding="utf-8")
    after = library.render(AgentRole.SECURITY, context, _config())
    assert after.version == first.version

    assert "COMMON RULES v1" in first.messages[0].content
    assert "ROLE:security" in first.messages[-1].content


def test_common_rules_declare_marker_content_as_data() -> None:
    library = PromptLibrary()
    prompt = library.render(AgentRole.SECURITY, _context(), _config())
    assert "待评审的数据" in prompt.messages[0].content


def test_repository_content_is_rendered_as_review_input(tmp_path: Path) -> None:
    _write_prompts(tmp_path)
    library = PromptLibrary(tmp_path)
    prompt = library.render(AgentRole.SECURITY, _context(), _config())
    user = prompt.messages[-1].content

    start = user.index("<<<REVIEW_INPUT:")
    end = user.index("REVIEW_INPUT_END:", start)
    assert "-x = compute(1)" in user[start:end]

    context_start = user.index("<<<CONTEXT:")
    context_end = user.index("CONTEXT_END:", context_start)
    assert 'path="src/app.py"' in user[context_start:context_end]
    assert "x = compute(2)" in user[context_start:context_end]

    assert prompt.messages[0].role == "system"
    assert prompt.messages[-1].role == "user"


def test_arbitration_prompt_includes_diff(tmp_path: Path) -> None:
    _write_prompts(tmp_path)
    library = PromptLibrary(tmp_path)
    context = ReviewContext(raw_input="@@ -1,2 +1,2 @@\n-old\n+new", anchors=())
    prompt = library.render_arbitration(context, (), _config())
    user = prompt.messages[-1].content
    start = user.index("<<<REVIEW_INPUT:")
    end = user.index("REVIEW_INPUT_END:", start)
    assert "-old\n+new" in user[start:end]


def test_template_snapshot_changes_when_override_changes(tmp_path: Path) -> None:
    _write_prompts(tmp_path)
    library = PromptLibrary(tmp_path)
    context = _context()

    base = library.render(AgentRole.SECURITY, context, _config())
    focused = library.render(AgentRole.SECURITY, context, _config(focus="重点关注错误处理"))
    overridden = library.render(
        AgentRole.SECURITY,
        context,
        _config(prompt_overrides={AgentRole.SECURITY: "ROLE:security scope（本次覆盖）"}),
    )

    assert base.version != focused.version
    assert focused.version != overridden.version
    assert base.version != overridden.version
    assert base.messages[0].content == focused.messages[0].content
    assert "重点关注错误处理" in focused.messages[-1].content
    assert "本次覆盖" in overridden.messages[-1].content


def test_template_version_is_stable_across_inputs(tmp_path: Path) -> None:
    _write_prompts(tmp_path)
    library = PromptLibrary(tmp_path)
    config = _config()
    context_one = ReviewContext(raw_input="第一个 PR 的 diff", anchors=())
    context_two = ReviewContext(raw_input="另一个 PR 的 diff", anchors=())

    first = library.render(AgentRole.SECURITY, context_one, config)
    second = library.render(AgentRole.SECURITY, context_two, config)

    assert first.version == second.version
    assert first.messages != second.messages
