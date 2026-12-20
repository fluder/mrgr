from setuptools import setup, find_packages

setup(
    name="common",
    version="1.0",
    license="AGPL-3.0-or-later",
    author="Andrii Bohomolov",
    packages=find_packages(),
    install_requires=["pydantic>=2.0", "jsonpatch"],
)
