from setuptools import setup, find_packages

with open("requirements.txt") as f:
    requirements = [line.strip() for line in f if line.strip() and not line.startswith("#")]

setup(
    name="mrgr-agent",
    version="1.0",
    license="AGPL-3.0-or-later",
    author="Andrii Bohomolov",
    packages=find_packages(),
    package_data={
        "agent.infra.engines.agent.acp": ["env_vars.json", "memory_paths.json", "mock_scripts/*.json"],
        "agent.infra.engines.lsp": ["lspconfig_commands.json"],
        "agent.app.agent.prompts": ["templates/*.j2"],
        "agent.app.team": ["knowledge_templates/*.yaml"],
    },
    scripts=[
        "scripts/mrgr-agent",
        "scripts/mrgr",
        "scripts/mrgr-codegen",
    ],
    install_requires=requirements,
)
