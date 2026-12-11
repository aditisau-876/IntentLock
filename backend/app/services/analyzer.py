import ast, os, pathlib, re

IGNORE_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build"}
ALLOWED_EXT = {".py", ".js", ".jsx", ".ts", ".tsx", ".java", ".go", ".rb"}

class PythonInventory(ast.NodeVisitor):
    def __init__(self, rel, source):
        self.rel, self.source = rel, source
        self.items = []
        self.in_test = "test" in rel.lower()
    def visit_FunctionDef(self, node):
        kind = "test" if node.name.startswith("test_") or self.in_test else "function"
        self.items.append({"name":node.name,"kind":kind,"file_path":self.rel,
                           "line_start":node.lineno,"line_end":getattr(node,"end_lineno",node.lineno),
                           "text":node.name})
        self.generic_visit(node)
    visit_AsyncFunctionDef = visit_FunctionDef
    def visit_ClassDef(self, node):
        self.items.append({"name":node.name,"kind":"class","file_path":self.rel,
                           "line_start":node.lineno,"line_end":getattr(node,"end_lineno",node.lineno),
                           "text":node.name})
        self.generic_visit(node)
    def visit_Import(self, node):
        for n in node.names:
            self.items.append({"name":n.name,"kind":"import","file_path":self.rel,
                               "line_start":node.lineno,"line_end":node.lineno,"text":n.name})
    def visit_ImportFrom(self, node):
        self.items.append({"name":node.module or "","kind":"import","file_path":self.rel,
                           "line_start":node.lineno,"line_end":node.lineno,"text":node.module or ""})

def analyze_repository(root):
    inventory, files, errors = [], [], []
    root = pathlib.Path(root)
    for current, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in IGNORE_DIRS]
        for name in names:
            path = pathlib.Path(current) / name
            if path.suffix.lower() not in ALLOWED_EXT:
                continue
            try:
                if path.stat().st_size > 1_000_000:
                    continue
                source = path.read_text(encoding="utf-8", errors="replace")
                rel = path.relative_to(root).as_posix()
                files.append({"path":rel,"extension":path.suffix.lower(),"lines":len(source.splitlines())})
                if path.suffix.lower() == ".py":
                    try:
                        tree = ast.parse(source)
                        visitor = PythonInventory(rel, source)
                        visitor.visit(tree)
                        inventory.extend(visitor.items)
                        # Detect route decorators such as @app.get / @router.post
                        for node in ast.walk(tree):
                            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                                for dec in node.decorator_list:
                                    seg = ast.get_source_segment(source, dec) or ""
                                    if re.search(r"\.(get|post|put|delete|patch)\s*\(", seg):
                                        inventory.append({"name":node.name,"kind":"route","file_path":rel,
                                          "line_start":node.lineno,"line_end":getattr(node,"end_lineno",node.lineno),
                                          "text":seg + " " + node.name})
                    except SyntaxError as e:
                        errors.append(f"{rel}: syntax error at line {e.lineno}")
                else:
                    # Lightweight text index for non-Python files; not a full parser.
                    for i, line in enumerate(source.splitlines(), 1):
                        if re.search(r"\b(function|class|export\s+(async\s+)?function|def)\s+\w+", line):
                            inventory.append({"name":line.strip()[:120],"kind":"symbol","file_path":rel,
                                              "line_start":i,"line_end":i,"text":line.strip()[:120]})
            except OSError:
                continue
    return {"files":files,"symbols":inventory,"errors":errors}
