"""Matchers: built-ins, multi-label results, explicit descent, and keys that keep their label."""

import ast

from ratchets import COMPUTED_IMPORT, Matcher, Tree, call_to, literal, ref_to, sites


def found(source, match, **kw):
    return sites(Tree.from_sources({"m.py": source}), match, rule="r", fix="", **kw).found


def test_call_to_sees_both_spellings_and_calls_nested_in_arguments():
    """Descending after a match retires siftd's one-sweep-per-leaf workaround."""
    source = "def f():\n    outer(inner(x), mod.inner(y))\n"
    assert found(source, call_to("outer", "inner")) == {"m::f[outer]": 1, "m::f[inner]": 2}


def test_literal_counts_an_f_string_once_and_skips_docstrings():
    source = (
        'def f(p):\n    """INSERT INTO t"""\n    run(f"INSERT INTO t {p} INSERT INTO t")\n    run("INSERT INTO t")\n'
    )
    assert found(source, literal(r"INSERT INTO t", label="write")) == {"m::f[write]": 2}


def test_literal_matches_an_empty_string_when_the_regex_does():
    assert found('x = ""\ny = f"{x}"\nz = "a"\n', literal(r"^$", label="empty")) == {"m::<module>[empty]": 2}


def test_ref_to_sees_names_attributes_and_imports_under_any_alias():
    source = "from x import door as d\ndef f():\n    return door, mod.door\n"
    assert found(source, ref_to("door")) == {"m::<module>[door]": 1, "m::f[door]": 2}


def test_ref_to_sees_references_inside_a_matched_attribute():
    """A matched `x.bar` must not hide `x` itself, or a reference in the receiver's call arguments."""
    source = "def f():\n    return foo.bar, make(secret).bar, bar.bar\n"
    assert found(source, ref_to("foo", "bar", "secret")) == {"m::f[foo]": 1, "m::f[bar]": 4, "m::f[secret]": 1}


# Fix 3: a matcher may return several labels for one node.
def test_a_matcher_may_count_one_node_under_several_labels():
    markers = ("mode=ro", "immutable=1")

    def uri(node, scope):
        text = node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""
        return [m for m in markers if m in text] or None

    source = "def outer():\n    async def inner(p):\n        return f'{p}?mode=ro&immutable=1'\n"
    assert found(source, uri) == {"m::outer.inner[mode=ro]": 1, "m::outer.inner[immutable=1]": 1}


# Fix 3: descent is a visible, settable property of every matcher, built-in or custom.
def test_descent_is_explicit_on_built_ins_and_settable_on_custom_matchers():
    assert call_to("f").descend is True and COMPUTED_IMPORT.descend is True and ref_to("x").descend is True
    assert literal("x", label="x").descend is False

    def any_call(node, scope):
        return "call" if isinstance(node, ast.Call) else None

    source = "f(g(h()))\n"
    assert found(source, any_call) == {"m::<module>[call]": 1}  # a plain function stops at a match
    assert found(source, Matcher(any_call, descend=True)) == {"m::<module>[call]": 3}


# Fix 6: the label is always part of the key, for one label or many, per scope or per module.
def test_keys_always_carry_the_label_so_a_second_label_does_not_rename_the_first():
    one = found("a()\n", call_to("a", "b"))
    two = found("a()\nb()\n", call_to("a", "b"))
    assert one == {"m::<module>[a]": 1}
    assert two == {"m::<module>[a]": 1, "m::<module>[b]": 1}
    assert set(one) <= set(two)


def test_per_module_keys_keep_the_label():
    source = "def f():\n    raise ValueError()\ndef g():\n    raise RuntimeError()\n    raise ValueError()\n"

    def bare_raise(node, scope):
        if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
            return node.exc.func.id
        return None

    assert found(source, bare_raise, per="module") == {"m[ValueError]": 2, "m[RuntimeError]": 1}


# Fix 7: a renamed dynamic importer is itself a computed import; an identity rename is not.
def test_computed_import_flags_renamed_importers_and_non_literal_targets():
    source = (
        "from importlib import import_module as _import_module\n"  # painted's lazy facades
        "from importlib import import_module as import_module\n"  # identity: not a rename
        "import importlib\n"
        "def lazy(name):\n"
        "    return _import_module(name, __name__)\n"  # invisible through the rename
        "def computed(name):\n"
        "    return importlib.import_module(name)\n"
        "def literal_ok():\n"
        "    return importlib.import_module('json'), __import__('os')\n"
        "def by_file(p):\n"
        "    return importlib.util.spec_from_file_location('x', p)\n"
        "def by_dunder(dep):\n"
        "    __import__(dep)\n"
    )
    assert found(source, COMPUTED_IMPORT) == {
        "m::<module>[import_module]": 1,
        "m::computed[import_module]": 1,
        "m::by_file[spec_from_file_location]": 1,
        "m::by_dunder[__import__]": 1,
    }


# Fix 7: `from .renderer import Renderer as Renderer` is a re-export, not a rename of a door.
def test_call_to_ignores_identity_re_exports_and_counts_real_renames():
    source = "from .renderer import Renderer as Renderer\nfrom .doors import open_db as od\nod()\n"
    tree = Tree.from_sources({"p/__init__.py": source, "p/renderer.py": "", "p/doors.py": ""})
    report = sites(tree, call_to("Renderer", "open_db"), rule="r", fix="")
    assert report.found == {"p::<module>[open_db]": 1}


def test_a_dotted_import_is_renamed_only_when_its_last_part_changes():
    source = "import pkg.open_db as od\nimport pkg.open_db as open_db\n"
    assert found(source, call_to("open_db")) == {"m::<module>[open_db]": 1}
    assert found(source, ref_to("open_db")) == {"m::<module>[open_db]": 2}
