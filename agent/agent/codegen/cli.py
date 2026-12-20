import importlib
from pathlib import Path

import click
from jinja2 import Environment, Template

from .introspect import ModelSpec, collect_specs, error_subclasses, load_class


def _load_template(env: Environment, path: str) -> Template:
    return env.from_string(Path(path).read_text())


def _write_specs(env: Environment, specs: list[ModelSpec], template_path: str, index_template_path: str, out_dir: str) -> None:
    store_template = _load_template(env, template_path)
    index_template = _load_template(env, index_template_path)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for stale in out.glob("*.generated.ts"):
        stale.unlink()
    for spec in specs:
        (out / f"{spec.name}.generated.ts").write_text(store_template.render(spec=spec))
    (out / "index.ts").write_text(index_template.render(specs=specs))


@click.command()
@click.option(
    "--class",
    "class_paths",
    multiple=True,
    help="Dotted path to an @observable class to generate a mobx store for, "
    "e.g. agent.app.session:Session. Repeatable -- every @observable/BaseModel "
    "class and Enum transitively reachable through its fields is generated too.",
)
@click.option("--template", "template_path", type=click.Path(exists=True, dir_okay=False), help="Jinja2 template for the mobx store shape.")
@click.option("--index-template", "index_template_path", type=click.Path(exists=True, dir_okay=False), help="Jinja2 template for the store index.ts barrel.")
@click.option("--out", "out_dir", type=click.Path(file_okay=False), help="Directory for the generated store .generated.ts files.")
@click.option(
    "--error-base",
    "error_bases",
    multiple=True,
    help="Dotted path to an RpcError base class, e.g. api_interface.errors:RpcError. "
    "Every subclass (transitively) is generated as a typed TS error class.",
)
@click.option(
    "--error-import",
    "error_imports",
    multiple=True,
    help="Module to import before scanning for RpcError subclasses, so they register "
    "(e.g. agent.shared.types.repository). Repeatable.",
)
@click.option("--error-template", "error_template_path", type=click.Path(exists=True, dir_okay=False), help="Jinja2 template for the error class shape.")
@click.option("--error-index-template", "error_index_template_path", type=click.Path(exists=True, dir_okay=False), help="Jinja2 template for the error index.ts barrel.")
@click.option("--error-out", "error_out_dir", type=click.Path(file_okay=False), help="Directory for the generated error .generated.ts files.")
def main(
    class_paths: tuple[str, ...],
    template_path: str | None,
    index_template_path: str | None,
    out_dir: str | None,
    error_bases: tuple[str, ...],
    error_imports: tuple[str, ...],
    error_template_path: str | None,
    error_index_template_path: str | None,
    error_out_dir: str | None,
) -> None:
    env = Environment(trim_blocks=True, lstrip_blocks=True, keep_trailing_newline=True)

    if class_paths:
        if not (template_path and index_template_path and out_dir):
            raise click.UsageError("--template, --index-template and --out are required with --class")
        specs = collect_specs([load_class(p) for p in class_paths])
        _write_specs(env, specs, template_path, index_template_path, out_dir)
        click.echo(f"Generated {len(specs)} store(s) into {out_dir}")

    if error_bases:
        if not (error_template_path and error_index_template_path and error_out_dir):
            raise click.UsageError("--error-template, --error-index-template and --error-out are required with --error-base")
        for module in error_imports:
            importlib.import_module(module)
        subclasses: list[type] = []
        for base in error_bases:
            for sub in error_subclasses(load_class(base)):
                if sub not in subclasses:
                    subclasses.append(sub)
        error_specs = collect_specs(subclasses)
        _write_specs(env, error_specs, error_template_path, error_index_template_path, error_out_dir)
        click.echo(f"Generated {len(error_specs)} error(s) into {error_out_dir}")


if __name__ == "__main__":
    main()
