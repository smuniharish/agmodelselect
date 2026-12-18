# Agent Skills

AGModelSelect publishes two [Agent Skills](https://agentskills.io). They give a
coding agent the instructions, references, scripts, templates, and tests it
needs to use AGModelSelect correctly. They work in Claude Code, Codex, Cursor,
GitHub Copilot, and any other agent that reads the open Agent Skills format.

<div class="ams-agentic" markdown>

## Agentic installation

Install the skills so your coding agent knows how to:

- register language, reasoning, embedding, and reranking models with honest
  evidence;
- select under hard constraints and explain the decision;
- execute a plan with authorized fallback, sync, async, or streaming;
- extend AGModelSelect with adapters, stores, evaluators, and event sinks.

=== "Ask your coding agent"

    Give your coding agent the repository and let it install the skills it
    needs.

    ```text title="Agent instruction"
    Install the Agent Skills from https://github.com/smuniharish/agmodelselect
    (agmodelselect-skills/skills/agmodelselect and
    agmodelselect-skills/skills/agmodelselect-extend) into this project, run
    the agmodelselect skill's scripts/verify_setup.py, then add model
    selection to this application with agmodelselect, following the skill's
    workflow and rules.
    ```

=== "skills CLI"

    The [skills CLI](https://github.com/vercel-labs/skills) finds both skills
    in the repository and installs them for the agents in your project. It
    needs Node.js 22.20 or later.

    ```bash
    npx skills add smuniharish/agmodelselect
    ```

    To install a single skill, add `--skill agmodelselect` or
    `--skill agmodelselect-extend`. Add `-g` to install it for every project.

=== "Manual installation"

    Copy the skill directories into your agent's skills directory, for
    example:

    ```bash
    git clone --depth 1 https://github.com/smuniharish/agmodelselect.git
    cp -r agmodelselect/agmodelselect-skills/skills/agmodelselect .agents/skills/agmodelselect
    cp -r agmodelselect/agmodelselect-skills/skills/agmodelselect-extend .agents/skills/agmodelselect-extend
    ```

    [Install in your agent](install.md) lists the directory each agent reads.

</div>

## The skills

<div class="grid cards" markdown>

-   :material-play-circle-outline:{ .lg .middle } __[agmodelselect](agmodelselect.md)__

    ---

    Adds AGModelSelect to an LLM application. Covers registration, evidence,
    hard constraints, strategies, decisions, fallback plans, execution, the
    framework bridges, and troubleshooting.

    Includes an offline setup check and a selection-policy test template.

-   :material-puzzle-outline:{ .lg .middle } __[agmodelselect-extend](agmodelselect-extend.md)__

    ---

    Extends AGModelSelect. Use it to write an adapter for another client or
    framework, a durable `MetadataStore`, a `MetricEvaluator`, or an
    `EventSink`.

    Includes templates with their tests and a store contract checker.

</div>

Each skill tells the agent when to use the other one, so you can install both
and the agent picks the right one. If your application only uses
AGModelSelect, `agmodelselect` alone is enough.

## Use them

Once installed, describe the task. The agent loads a skill when the task
matches it:

| You ask | Skill |
| --- | --- |
| "Replace our hard-coded model routing with a cost-limited choice." | `agmodelselect` |
| "Why did selection return no model?" | `agmodelselect` |
| "Fall back to a backup model when the primary times out." | `agmodelselect` |
| "Use our LangChain chat model with agmodelselect." | `agmodelselect` |
| "Write an adapter for our in-house gateway client." | `agmodelselect-extend` |
| "Persist the registry in PostgreSQL, with tests that prove it works." | `agmodelselect-extend` |

You can also invoke a skill by name: `/agmodelselect` or
`/agmodelselect-extend` in Claude Code, Cursor, and GitHub Copilot, and
`$agmodelselect` or `$agmodelselect-extend` in Codex.

Both skills teach the agent the rules that keep an integration correct:

- never invent cost, latency, or quality evidence;
- never weaken a hard constraint to get a selection;
- never execute during selection, or fall back to a model outside the plan;
- never weaken a store promise to make a test pass.

## Next steps

<div class="grid cards" markdown>

-   :material-download:{ .lg .middle } __[Install in your agent](install.md)__

    ---

    Where each agent looks for skills, and how to verify and update an
    installation.

-   :material-check-decagram-outline:{ .lg .middle } __[Evaluation](evaluation.md)__

    ---

    How the skills are tested in CI and evaluated against real tasks.

</div>
