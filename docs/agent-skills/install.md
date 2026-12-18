# Install in your agent

Each skill is one directory with `SKILL.md` at its root: `agmodelselect` and
`agmodelselect-extend`. Every agent that supports the
[Agent Skills format](https://agentskills.io/specification) reads the same
directories, so there is no separate copy per agent.

## With the skills CLI

The [skills CLI](https://github.com/vercel-labs/skills) finds both skills in
the repository, detects the agents in your project, and installs the skills
into each agent you choose. It needs Node.js 22.20 or later.

```bash
npx skills add smuniharish/agmodelselect                                # choose interactively
npx skills add smuniharish/agmodelselect --skill agmodelselect          # only the core skill
npx skills add smuniharish/agmodelselect --skill agmodelselect-extend   # only the extension skill
```

| Option | Effect |
| --- | --- |
| `-g` | Install for every project instead of the current one |
| `-a claude-code` | Install for one agent; see the CLI's [agent list](https://github.com/vercel-labs/skills/blob/main/docs/agents.md) |

## Manually

Copy each complete skill directory, including `SKILL.md`, `references/`,
`scripts/`, and `assets/`, into one of the locations for your agent. The
[`agmodelselect`](https://github.com/smuniharish/agmodelselect/tree/main/agmodelselect-skills/skills/agmodelselect)
and [`agmodelselect-extend`](https://github.com/smuniharish/agmodelselect/tree/main/agmodelselect-skills/skills/agmodelselect-extend)
directories are in the repository. Their `evals/` folders only test the
skills, so you can leave them out.

=== "Claude Code"

    | Scope | Destination |
    | --- | --- |
    | Current repository | `.claude/skills/<skill>/` |
    | All local projects | `~/.claude/skills/<skill>/` |

    Restart Claude Code. It selects a skill when the task matches, or invoke
    it with `/agmodelselect` or `/agmodelselect-extend`. See
    [Claude Code Skills](https://code.claude.com/docs/en/skills).

=== "Codex"

    | Scope | Destination |
    | --- | --- |
    | Current repository | `.agents/skills/<skill>/` |
    | All local projects | `~/.agents/skills/<skill>/` |

    Codex detects new skills automatically; restart it if a skill doesn't
    appear. Invoke one with `$agmodelselect` or `$agmodelselect-extend`, or
    list skills with `/skills`. See
    [Codex Skills](https://learn.chatgpt.com/docs/build-skills).

=== "Cursor"

    | Scope | Destination |
    | --- | --- |
    | Current repository | `.agents/skills/<skill>/` or `.cursor/skills/<skill>/` |
    | All local projects | `~/.agents/skills/<skill>/` or `~/.cursor/skills/<skill>/` |

    Restart Cursor. In Agent chat, type `/` and select the skill, or let
    Cursor activate it from its description. See
    [Cursor Agent Skills](https://cursor.com/docs/skills).

=== "GitHub Copilot"

    | Scope | Destination |
    | --- | --- |
    | Current repository | `.agents/skills/<skill>/`, `.github/skills/<skill>/` or `.claude/skills/<skill>/` |
    | All local projects | `~/.agents/skills/<skill>/` or `~/.copilot/skills/<skill>/` |

    In Copilot CLI, start a new session or run `/skills reload`, then check
    with `/skills info agmodelselect`. Invoke a skill with `/agmodelselect`
    or `/agmodelselect-extend`. See
    [Adding agent skills for GitHub Copilot CLI](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills).

=== "Other agents"

    Copy the skill folders into the skills directory your agent documents.
    The skills use only standard `SKILL.md` frontmatter, so they need no
    agent-specific adapter.

    If an agent needs a manifest or registry entry, add only a thin adapter
    that points to these directories. Don't copy the instructions.

## Verify

1. Each installed directory is named after its skill (`agmodelselect` or
   `agmodelselect-extend`) and contains `SKILL.md`.
2. Your agent lists the skills, if it has a skill list.
3. From your project's Python environment, the setup check passes:

    ```bash
    python <skills directory>/agmodelselect/scripts/verify_setup.py
    ```

    The last line is `All checks passed.` Add `--json` to print one JSON
    object.

4. If you installed `agmodelselect-extend`, its store template passes the
   store contract:

    ```bash
    cd <skills directory>/agmodelselect-extend
    python scripts/check_store.py store_template:create_store --path assets
    ```

    The last line is `All 10 store promises held.`

## Update

Run `npx skills update`, or replace the installed folders with the latest
directories from the repository, then restart or reload your agent. Each
skill's `metadata.version` matches the AGModelSelect release it describes.
