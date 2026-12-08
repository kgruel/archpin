"""Tree: path keys, module names, relative resolution, kinds, scopes, and unreadable input."""

import ast

import pytest

from ratchets import ALL, COMPUTED_IMPORT, RUNTIME, Allow, Tree, call_to, imports, layers, literal, sites


def edges_of(tree, kinds=ALL):
    return {(e.module, e.scope, e.target, e.name, e.kind) for e in tree.edges(kinds)}


# Fix 8: from_sources takes POSIX paths, and they decide package-vs-module resolution.
def test_from_sources_keys_are_posix_paths_that_decide_package_or_module():
    tree = Tree.from_sources(
        {
            "pkg/__init__.py": "from . import mod\nfrom .mod import thing\n",
            "pkg/mod.py": "from . import sibling\nfrom .sibling import x\n",
            "pkg/sibling.py": "",
        }
    )
    assert tree.modules == {"pkg", "pkg.mod", "pkg.sibling"}
    assert edges_of(tree) == {
        # In a package's __init__, `.` is the package itself.
        ("pkg", "<module>", "pkg.mod", None, "eager"),
        ("pkg", "<module>", "pkg.mod", "thing", "eager"),
        # In a plain module, `.` is the module's parent package.
        ("pkg.mod", "<module>", "pkg.sibling", None, "eager"),
        ("pkg.mod", "<module>", "pkg.sibling", "x", "eager"),
    }
    assert tree.lines() == {"pkg/__init__.py": 2, "pkg/mod.py": 2, "pkg/sibling.py": 0}


def test_only_a_file_named_init_is_a_package():
    tree = Tree.from_sources(
        {"pkg/__init__.py": "", "pkg/my__init__.py": "from . import sibling\n", "pkg/sibling.py": ""}
    )
    assert edges_of(tree) == {("pkg.my__init__", "<module>", "pkg.sibling", None, "eager")}


BAD_KEYS = ["/abs/mod.py", "pkg\\mod.py", "pkg/mod.txt", "../mod.py", "__init__.py"]
DEGENERATE_KEYS = [".py", "./mod.py", "pkg//mod.py", "pkg/./mod.py", "pkg/.py", "pkg/a.b.py"]


@pytest.mark.parametrize("bad", BAD_KEYS + DEGENERATE_KEYS)
def test_from_sources_rejects_keys_that_are_not_relative_posix_module_paths(bad):
    with pytest.raises(ValueError):
        Tree.from_sources({bad: ""})


def test_load_keys_paths_relative_to_the_repo(tmp_path):
    pkg = tmp_path / "src" / "pkg"
    (pkg / "sub").mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "sub" / "__init__.py").write_text("from .. import leaf\n")
    (pkg / "leaf.py").write_text("x = 1\ny = 2")
    (pkg / "__pycache__").mkdir()
    (pkg / "__pycache__" / "stale.py").write_text("")
    tree = Tree.load(pkg, repo=tmp_path)
    assert tree.modules == {"pkg", "pkg.sub", "pkg.leaf"}
    assert tree.lines() == {"src/pkg/__init__.py": 0, "src/pkg/sub/__init__.py": 1, "src/pkg/leaf.py": 2}
    assert {(e.module, e.target, e.path, e.line) for e in tree.edges()} == {
        ("pkg.sub", "pkg.leaf", "src/pkg/sub/__init__.py", 1)
    }


def test_load_reads_sources_as_python_does_and_undecodable_bytes_are_unparsable(tmp_path):
    pkg = tmp_path / "pkg"
    (pkg / "folder.py").mkdir(parents=True)  # a directory, not a source
    (pkg / "__init__.py").write_bytes(b"\xef\xbb\xbfx = 1\r\ny = 2\r\n")  # BOM and CRLF
    (pkg / "latin.py").write_bytes("# -*- coding: latin-1 -*-\nname = 'café'\n".encode("latin-1"))
    (pkg / "corrupt.py").write_bytes(b"x = '\xff'\n")
    tree = Tree.load(pkg, repo=tmp_path)
    assert tree.modules == {"pkg", "pkg.latin", "pkg.corrupt"}
    assert tree.lines() == {"pkg/__init__.py": 2, "pkg/latin.py": 2, "pkg/corrupt.py": 1}
    report = sites(tree, literal("café", label="cafe"), rule="r", fix="")
    assert report.found == {"pkg.latin::<module>[cafe]": 1}
    assert report.keys("UNPARSABLE") == {"pkg/corrupt.py"}, report.render()


def test_kinds_eager_lazy_typing_dynamic():
    tree = Tree.from_sources(
        {
            "p/__init__.py": "",
            "p/m.py": (
                "import os\n"
                "from typing import TYPE_CHECKING\n"
                "import importlib\n"
                "if TYPE_CHECKING:\n"
                "    import a_typing\n"
                "else:\n"
                "    import a_else\n"
                "class C:\n"
                "    import in_class\n"
                "    def meth(self):\n"
                "        import in_method\n"
                "        if typing.TYPE_CHECKING:\n"
                "            import typing_in_method\n"
                "def f():\n"
                "    importlib.import_module('literal.mod')\n"
                "    importlib.import_module('.rel', __package__)\n"  # relative: computed, not an edge
            ),
        }
    )
    assert edges_of(tree) == {
        ("p.m", "<module>", "os", None, "eager"),
        ("p.m", "<module>", "typing", "TYPE_CHECKING", "eager"),
        ("p.m", "<module>", "importlib", None, "eager"),
        ("p.m", "<module>", "a_typing", None, "typing"),
        ("p.m", "<module>", "a_else", None, "eager"),
        ("p.m", "C", "in_class", None, "eager"),
        ("p.m", "C.meth", "in_method", None, "lazy"),
        ("p.m", "C.meth", "typing_in_method", None, "typing"),
        ("p.m", "f", "literal.mod", None, "dynamic"),
    }
    assert {e.kind for e in tree.edges()} == set(RUNTIME)
    # A relative literal is classified, not chased: it must be declared like any computed import.
    assert sites(tree, COMPUTED_IMPORT, rule="c", fix="").found == {"p.m::f[import_module]": 1}


def test_dunder_import_reaches_its_literal_fromlist_and_anything_else_is_computed():
    """`__import__("pkg", fromlist=["storage"])` executes `from pkg import storage`; it is not an import of pkg."""
    source = (
        "def literal():\n"
        "    __import__('pkg.a')\n"
        "    __import__('pkg', globals(), locals(), ['storage', 'thing'])\n"
        "    __import__('pkg', fromlist=('storage',))\n"
        "    __import__('pkg', fromlist=None)\n"
        "def computed(kw, rest, names):\n"
        "    __import__('pkg', fromlist=names)\n"
        "    __import__('pkg', **kw)\n"
        "    __import__('pkg', *rest)\n"
        "    __import__('pkg', globals(), locals(), (), 1)\n"
        "    __import__('pkg', level=1)\n"
    )
    tree = Tree.from_sources({"pkg/__init__.py": "", "pkg/a.py": "", "pkg/storage.py": "", "m.py": source})
    assert edges_of(tree) == {
        ("m", "literal", "pkg.a", None, "dynamic"),
        ("m", "literal", "pkg.storage", None, "dynamic"),
        ("m", "literal", "pkg", "thing", "dynamic"),
        ("m", "literal", "pkg", None, "dynamic"),
    }
    assert sites(tree, COMPUTED_IMPORT, rule="c", fix="").found == {"m::computed[__import__]": 5}


def test_a_def_inside_type_checking_stays_typing():
    """A def or method under `if TYPE_CHECKING:` never runs, so its imports are not lazy."""
    source = (
        "if TYPE_CHECKING:\n    def f():\n        import t\n    class C:\n        def g(self):\n            import u\n"
    )
    assert edges_of(Tree.from_sources({"m.py": source})) == {
        ("m", "f", "t", None, "typing"),
        ("m", "C.g", "u", None, "typing"),
    }


def test_nested_attribution_is_by_qualname_so_two_classes_methods_do_not_collide():
    tree = Tree.from_sources(
        {
            "m.py": (
                "class A:\n    def render(self): go()\n"
                "class B:\n    def render(self): go()\n"
                "def outer():\n    def inner(): go()\n    go()\n"
                "go()\n"
            )
        }
    )
    report = sites(tree, call_to("go"), rule="go", fix="")
    assert report.found == {
        "m::A.render[go]": 1,
        "m::B.render[go]": 1,
        "m::outer.inner[go]": 1,
        "m::outer[go]": 1,
        "m::<module>[go]": 1,
    }


def test_scope_offers_module_path_qualname_source_and_docstrings():
    source = '"""doc"""\nclass K:\n    def f(self):\n        "fdoc"\n        return "text"\n'
    seen = []

    def spy(node, scope):
        if isinstance(node, ast.Constant):
            seen.append(
                (
                    scope.module,
                    scope.path,
                    scope.qualname,
                    scope.is_docstring(node),
                    ast.get_source_segment(scope.source, node),
                )
            )

    Tree.from_sources({"pkg/k.py": source}).hits(spy)
    assert seen == [
        ("pkg.k", "pkg/k.py", "<module>", True, '"""doc"""'),
        ("pkg.k", "pkg/k.py", "K.f", True, '"fdoc"'),
        ("pkg.k", "pkg/k.py", "K.f", False, '"text"'),
    ]


# Fix 8 (second half) and invariant 5: unreadable input is a finding on every rule, and no
# allowlist can hold it.
def test_a_syntax_error_is_an_unallowlistable_finding_on_every_rule():
    tree = Tree.from_sources({"p/__init__.py": "", "p/ok.py": "x = 1\n", "p/bad.py": "def broken(:\n"})
    unparsable_everywhere = [
        sites(tree, call_to("x"), rule="s", fix="", allow=Allow(pin=1, entries={"p/bad.py": _exempt()})),
        imports(tree, rule="i", within=["p.ok"], forbid=["os"], fix=""),
        layers(tree, rule="l", groups={"all": ["p.*"]}, may_import={}),
    ]
    for report in unparsable_everywhere:
        assert report.keys("UNPARSABLE") == {"p/bad.py"}, report.render()
        assert any(f.where == "p/bad.py:1" for f in report.findings)
    assert "p.bad" in tree.modules


def test_a_relative_import_past_the_top_is_unresolvable_on_every_rule():
    tree = Tree.from_sources({"p/__init__.py": "", "p/m.py": "from ... import x\n", "top.py": "from . import y\n"})
    report = sites(tree, literal("never", label="n"), rule="s", fix="")
    assert report.keys("UNRESOLVABLE") == {"p.m -> ...", "top -> ."}
    assert layers(tree, rule="l", groups={"a": ["p.*", "top"]}, may_import={}).keys("UNRESOLVABLE") == {
        "p.m -> ...",
        "top -> .",
    }


def test_deep_valid_source_is_walked_and_source_too_deep_for_python_is_unparsable():
    chain = "x = " + " + ".join(["go()"] * 2000) + "\n"
    elifs = (
        "if a:\n    pass\n" + "".join(f"elif a == {i}:\n    pass\n" for i in range(500)) + "else:\n    import deep\n"
    )
    too_deep = "x = " + " + ".join(["a"] * 20000) + "\n"  # ast.parse itself gives up
    tree = Tree.from_sources({"chain.py": chain, "elifs.py": elifs, "too_deep.py": too_deep})
    assert [e.target for e in tree.edges()] == ["deep"]
    report = sites(tree, call_to("go"), rule="r", fix="")
    assert report.found == {"chain::<module>[go]": 2000}
    assert report.keys("UNPARSABLE") == {"too_deep.py"}


def test_duplicate_module_names_are_refused():
    with pytest.raises(ValueError, match="module 'p.m'"):
        Tree.from_sources({"p/m.py": "", "p/m/__init__.py": ""})


def test_lines_counts_physical_lines_or_code_lines():
    tree = Tree.from_sources({"a.py": "", "b.py": "x", "c.py": "x\n", "d.py": "x\n\n# c\ny"})
    assert tree.lines() == {"a.py": 0, "b.py": 1, "c.py": 1, "d.py": 4}
    source = '"""Doc\n\nstring."""\n\n# comment\ndef f(\n    a,  # trailing\n):\n    return a\n'
    assert Tree.from_sources({"m.py": source}).lines(code=True) == {"m.py": 7}
    assert Tree.from_sources({"bad.py": 'x = """open\n\n'}).lines(code=True) == {"bad.py": 2}  # untokenizable


def _exempt():
    from ratchets import Exempt

    return Exempt("tries to allowlist a parse error")
