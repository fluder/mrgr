from setuptools import setup, find_packages

setup(
    # The local version suffix cannot exist on the public index: pip never takes the package of the same name from there.
    name="common",
    version="1.0+mrgr",
    license="AGPL-3.0-or-later",
    author="Andrii Bohomolov",
    packages=find_packages(),
    install_requires=["pydantic>=2.0", "jsonpatch"],
)
