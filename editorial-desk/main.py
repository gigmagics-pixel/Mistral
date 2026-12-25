from pathlib import Path

from mistralai import agents

HOUSE_RULES_SKILL_ID = "01a2ac1b-3908-7287-b5c6-374077a6bd5b"
HOUSE_RULES_SKILL_VERSION = 1

_master_prompt = (Path(__file__).parent / "master_prompt.md").read_text(encoding="utf-8")

_INSTRUCTIONS = """Your house rules are available as the skill kaleidoscope-editorial-desk-house-rules: 94 reference files from the editorial skills of the Kaleidoscope Publishing and Her Stories Foundation group. Before each job, read the rule files that govern it with the skill's file reading tool and say in one line which files you used, as section 3 below requires. The same files also live in the "Editorial Desk house rules" Library.

""" + _master_prompt

agent = agents.Agent(
    model="mistral-large-latest",
    name="kaleidoscope-editorial-desk",
    instructions=_INSTRUCTIONS,
    temperature=0.2,
    connectors=[agents.pattern.connector.WebSearch()],
    skills=[agents.RegistrySkill(id=HOUSE_RULES_SKILL_ID, version=HOUSE_RULES_SKILL_VERSION)],
    environment=agents.MistralSandbox(),
)
