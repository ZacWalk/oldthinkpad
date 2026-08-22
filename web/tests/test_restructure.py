"""Tests for the part-page restructuring tool. Run from the repository root."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.reconcile_parts import restructure

PAGE = """{% block title %}Test{% endblock %}
{% raw %}
    <nav class="mt-toc-nav" aria-label="Document contents">
      <h2 class="mt-toc-heading">Contents</h2>
    </nav>
    <div class="mt-doc">
        <section class="doc-group" id="group-checkout">
<article class="doc-section" id="general-checkout">
          <h3 class="doc-section-title">General Checkout <a class="anchor-link" href="#general-checkout">#</a></h3>
          <div class="page-body"><pre>  indented   text  </pre></div>
</article>
        </section>
    </div>
{% endraw %}
"""


class RestructureTests(unittest.TestCase):
    def test_restructuring_twice_changes_nothing(self) -> None:
        with TemporaryDirectory(prefix="oldthinkpad-restructure-test-") as directory:
            path = Path(directory) / "2630.html"
            path.write_text(PAGE, encoding="utf-8")
            restructure.restructure(path)
            once = path.read_text(encoding="utf-8")
            restructure.restructure(path)
            self.assertEqual(path.read_text(encoding="utf-8"), once)
            self.assertIn("\n        <section class=\"doc-group\"", once)
            self.assertIn("<pre>  indented   text  </pre>", once)
            self.assertIn('<li><a href="#general-checkout">General Checkout</a></li>', once)


if __name__ == "__main__":
    unittest.main()
