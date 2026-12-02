import ast
import io
import tokenize
from pathlib import Path


def test_no_e731_or_e702():
    root = Path(__file__).resolve().parents[1]
    for path in sorted(root.glob('*.py')) + sorted((root / 'tests').glob('*.py')):
        source = path.read_text(encoding='utf-8')
        tree = ast.parse(source, feature_version=(3, 11))
        for node in ast.walk(tree):
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                assert not isinstance(node.value, ast.Lambda), (path, node.lineno)
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            assert not (token.type == tokenize.OP and token.string == ';'), (path, token.start)
