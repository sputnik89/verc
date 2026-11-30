"""Validate the AST and construct the program model."""

from typing import NoReturn

from pycparser import c_ast

from ..program.model import (
    BUILTINS, CHAR_TYPES, ELEMENT_TYPES, INTEGER_TYPES, POINTER_TYPES, ArrayDeclaration,
    ArrayType, CType, Function, Program, Type, arguments, call_expression, compatible, value_type,
)
from ..program.semantics import ARITHMETIC_OPERATORS, INTEGER_OPERATORS
from ..program.values import integer_literal
from .arrays import constant_int, initializers
from .parser import Unsupported


def reject(node: c_ast.Node, reason: str) -> NoReturn:
    raise Unsupported(f"{node.coord or '<input>'}: {reason}")


def validate_integer_literal(node: c_ast.Constant) -> int:
    try:
        return integer_literal(node.type, node.value)
    except ValueError as error:
        # Attach the literal's source location to the value parser's error.
        reject(node, str(error))


def check_declaration_specifiers(node: c_ast.Decl | c_ast.Typename) -> None:
    # These specifiers can affect storage or access. The model has no rules for them.
    if node.quals or getattr(node, "storage", []) or getattr(node, "funcspec", []) or getattr(node, "align", None):
        reject(node, "qualifiers, storage specifiers, and alignment are unsupported")


def declaration_type(node: c_ast.Decl | c_ast.Typename) -> CType:
    check_declaration_specifiers(node)
    return type_name(node.type)


def type_name(node: c_ast.Node) -> CType:
    if isinstance(node, c_ast.TypeDecl) and not node.quals and not node.align:
        if isinstance(node.type, c_ast.IdentifierType):
            # C permits several spellings of signed int.
            names = node.type.names
            if names in (["int"], ["signed"], ["signed", "int"], ["int", "signed"]):
                return CType.INT
            if names == ["void"]:
                return CType.VOID
            if names == ["char"]:
                return CType.CHAR
            if len(names) == 2 and set(names) == {"signed", "char"}:
                return CType.SIGNED_CHAR
            if len(names) == 2 and set(names) == {"unsigned", "char"}:
                return CType.UNSIGNED_CHAR
    if isinstance(node, c_ast.PtrDecl) and not node.quals:
        element = type_name(node.type)
        if element in POINTER_TYPES:
            return POINTER_TYPES[element]
    reject(node, "expected int, a char type, a pointer to one of these types, or void")


def signature(decl: c_ast.Decl) -> tuple[CType, tuple[tuple[str | None, CType], ...]]:
    # Built-ins get their signatures from the model and cannot be redeclared here.
    if decl.name in BUILTINS:
        reject(decl, f"{decl.name} is reserved")
    if decl.quals or decl.storage or decl.funcspec or decl.align:
        reject(decl, "function qualifiers and storage specifiers are unsupported")
    result = type_name(decl.type.type)
    nodes = decl.type.args.params if decl.type.args else []
    parameters = []
    for node in nodes:
        if not isinstance(node, (c_ast.Decl, c_ast.Typename)):
            reject(node, "expected a typed parameter")
        if isinstance(node.type, c_ast.ArrayDecl) and not node.type.dim_quals:
            check_declaration_specifiers(node)
            bound = node.type.dim
            if bound is not None and (
                not isinstance(bound, c_ast.Constant) or validate_integer_literal(bound) <= 0
            ):
                reject(node, "array parameters support [] or a positive literal bound")
            element = type_name(node.type.type)
            if element not in POINTER_TYPES:
                reject(node, "array parameters must decay to a supported pointer type")
            kind = POINTER_TYPES[element]
        else:
            kind = declaration_type(node)
        if kind is CType.VOID:
            # A sole unnamed void means the function takes zero arguments.
            if len(nodes) == 1 and isinstance(node, c_ast.Typename):
                break
            reject(node, "void is only allowed in an empty parameter list")
        if node.name in BUILTINS:
            reject(node, f"{node.name} is reserved")
        parameters.append((node.name, kind))
    return result, tuple(parameters)


def validate_program(tree: c_ast.FileAST, filename: str, entry: str) -> Program:
    # Collect definitions and signatures before checking any function bodies.
    functions: dict[str, Function] = {}
    signatures: dict[str, tuple[CType, tuple[CType, ...]]] = {}
    for item in tree.ext:
        if isinstance(item, c_ast.FuncDef) and not item.param_decls:
            decl = item.decl
        elif isinstance(item, c_ast.Decl) and isinstance(item.type, c_ast.FuncDecl):
            decl = item
        else:
            reject(item, "expected a function definition or prototype")

        name = decl.name
        result, parameters = signature(decl)
        # Compare types across declarations. A prototype can omit the parameter names.
        shape = result, tuple(kind for _, kind in parameters)
        if name in signatures and signatures[name] != shape:
            reject(decl, f"conflicting declaration of {name}")
        signatures[name] = shape
        if isinstance(item, c_ast.FuncDef):
            # Execution needs one body and a local binding for every argument.
            if name in functions or any(param is None for param, _ in parameters):
                reject(decl, "expected one definition with named parameters")
            functions[name] = Function(item, result, parameters)

    if entry not in functions:
        raise Unsupported(f"{filename}: entry function {entry!r} is undefined")
    # Only integer parameters can get values from outside the modeled program.
    if any(kind not in (CType.INT, *CHAR_TYPES) for _, kind in functions[entry].parameters):
        reject(functions[entry].definition, "entry parameters must be int or a char type")

    program = Program(functions, entry, {}, {}, {}, {})
    validator = Validator(program)
    # Walk in source order so a call still needs a declaration visible at that point.
    for item in tree.ext:
        decl = item.decl if isinstance(item, c_ast.FuncDef) else item
        validator.visible.add(decl.name)
        if isinstance(item, c_ast.FuncDef):
            validator.function(decl.name)
    validator.check_recursion()
    return program


class Validator:
    def __init__(self, program: Program):
        self.program = program
        self.visible: set[str] = set()
        self.calls: dict[str, set[str]] = {name: set() for name in program.functions}

    def function(self, name: str) -> None:
        self.current = name
        function = self.program.functions[name]
        # Parameters share the scope of the function body's outermost block.
        self.scopes: list[dict[str, Type]] = [{}]
        self.loop_depth = 0
        parameters = function.definition.decl.type.args
        if parameters and function.parameters:
            for node, (_, kind) in zip(parameters.params, function.parameters):
                self.declare(node, kind)
        for statement in function.definition.body.block_items or []:
            self.statement(statement)

    def check_recursion(self) -> None:
        # Ignore self-calls, then remove functions with no remaining callees.
        # If this process stalls, the call graph still contains a cycle.
        waiting_for = {name: targets - {name} for name, targets in self.calls.items()}
        # Keep reverse links so removing a leaf only affects its callers.
        callers = {name: set() for name in waiting_for}
        for caller, targets in waiting_for.items():
            for target in targets:
                callers[target].add(caller)
        ready = [name for name, targets in waiting_for.items() if not targets]
        while ready:
            name = ready.pop()
            del waiting_for[name]
            for caller in callers[name]:
                waiting_for[caller].remove(name)
                if not waiting_for[caller]:
                    ready.append(caller)
        if waiting_for:
            name = next(iter(waiting_for))
            reject(self.program.functions[name].definition, "only direct recursion is supported")

    def declare(self, node: c_ast.Decl, kind: Type) -> None:
        # Each scope gets one binding per name. An inner scope can shadow an outer binding.
        if node.name in BUILTINS or node.name in self.scopes[-1]:
            reject(node, f"reserved or duplicate identifier {node.name!r}")
        self.scopes[-1][node.name] = kind
        self.program.types[node] = kind

    def variable(self, node: c_ast.ID) -> Type:
        for scope in reversed(self.scopes):
            if node.name in scope:
                return scope[node.name]
        reject(node, f"undeclared variable {node.name!r}")

    def statement(self, node: c_ast.Node) -> None:
        if isinstance(node, c_ast.Compound):
            # Names declared inside braces disappear when this block ends.
            self.scopes.append({})
            for child in node.block_items or []:
                self.statement(child)
            self.scopes.pop()
        elif isinstance(node, c_ast.Decl):
            if isinstance(node.type, c_ast.ArrayDecl):
                self.array_declaration(node)
                return
            kind = declaration_type(node)
            if kind is CType.VOID:
                reject(node, "variables cannot have type void")
            # The initializer sees the newly declared name and type.
            self.declare(node, kind)
            if node.init is not None:
                self.convert(node.init, kind, allow_call=True)
        elif isinstance(node, c_ast.Assignment) and node.op == "=":
            kind = self.lvalue(node.lvalue)
            # A call result in an assignment must go straight to a named local.
            self.convert(node.rvalue, kind, allow_call=isinstance(node.lvalue, c_ast.ID))
        elif isinstance(node, c_ast.Assignment) and node.op in ("+=", "-=", "*=", "/=", "%="):
            if not isinstance(node.lvalue, c_ast.ID) or self.lvalue(node.lvalue) not in (CType.INT, *CHAR_TYPES):
                reject(node, "compound assignment requires an integer local")
            self.require_integer(node.rvalue)
        elif isinstance(node, c_ast.UnaryOp) and node.op in ("++", "--", "p++", "p--"):
            if not isinstance(node.expr, c_ast.ID) or self.lvalue(node.expr) not in (CType.INT, *CHAR_TYPES):
                reject(node, "increment and decrement require a standalone integer variable")
        elif isinstance(node, c_ast.If):
            # Validate every body, including one whose guard will turn out to be false.
            self.require_scalar(node.cond)
            self.statement(node.iftrue)
            if node.iffalse is not None:
                self.statement(node.iffalse)
        elif isinstance(node, (c_ast.While, c_ast.DoWhile)):
            self.require_scalar(node.cond)
            self.loop_body(node.stmt)
        elif isinstance(node, c_ast.For):
            # A variable declared by the initializer is visible through the update.
            self.scopes.append({})
            self.for_clause(node.init)
            if node.cond is not None:
                self.require_scalar(node.cond)
            self.for_clause(node.next)
            self.loop_body(node.stmt)
            self.scopes.pop()
        elif isinstance(node, (c_ast.Break, c_ast.Continue)):
            if self.loop_depth == 0:
                reject(node, "break and continue require an enclosing loop")
        elif isinstance(node, c_ast.Return):
            result = self.program.functions[self.current].result
            self.program.types[node] = result
            # A bare return belongs in a void function. Check the type of any return value.
            if (node.expr is None) != (result is CType.VOID):
                reject(node, "return does not match the function type")
            if node.expr is not None:
                self.convert(node.expr, result, allow_call=True)
        elif isinstance(node, c_ast.FuncCall):
            self.expression(node, allow_call=True)
        elif not isinstance(node, c_ast.EmptyStatement):
            reject(node, f"unsupported statement {type(node).__name__}")

    def loop_body(self, body: c_ast.Node) -> None:
        self.loop_depth += 1
        self.statement(body)
        self.loop_depth -= 1

    def for_clause(self, node: c_ast.Node | None) -> None:
        if node is None:
            return
        if isinstance(node, c_ast.DeclList):
            for declaration in node.decls:
                self.statement(declaration)
        elif isinstance(node, c_ast.ExprList):
            for expression in node.exprs:
                self.for_clause(expression)
        elif isinstance(node, (c_ast.Assignment, c_ast.FuncCall)) or (
            isinstance(node, c_ast.UnaryOp) and node.op in ("++", "--", "p++", "p--")
        ):
            self.statement(node)
        else:
            self.require_scalar(node)

    def array_declaration(self, node: c_ast.Decl) -> None:
        check_declaration_specifiers(node)
        dimensions = []
        declarator = node.type
        while isinstance(declarator, c_ast.ArrayDecl):
            if declarator.dim_quals or (declarator.dim is None and dimensions):
                reject(node, "only an outer array dimension can be inferred")
            if declarator.dim is not None:
                self.require_integer(declarator.dim)
            dimensions.append(declarator.dim)
            declarator = declarator.type

        element = type_name(declarator)
        if element not in POINTER_TYPES:
            reject(node, "arrays must contain int or char elements")
        shape = tuple(
            constant_int(dim, self.program.sizeof_types, self.program.types)
            if dim is not None else None for dim in dimensions
        )
        if any(size <= 0 for size in shape if size is not None):
            reject(node, "array bounds must be positive")
        entries = None
        if node.init is not None:
            if any(size is None for dim, size in zip(dimensions, shape) if dim is not None):
                reject(node, "array initializers require constant bounds")
            outer, entries = initializers(node.init, shape, element)
            if dimensions[0] is None:
                dimensions[0] = outer
                shape = (outer, *shape[1:])
        elif dimensions[0] is None:
            reject(node, "an unsized array needs an initializer")
        self.declare(node, ArrayType(element, shape))
        for _, expression in entries or ():
            if not isinstance(expression, int):
                self.convert(expression, element)
                # An initializer reading its own array can depend on initialization order.
                pending = [expression]
                while pending:
                    member = pending.pop()
                    if isinstance(member, c_ast.ID) and member.name == node.name:
                        reject(member, "an initializer cannot read its own array")
                    if not (isinstance(member, c_ast.UnaryOp) and member.op == "sizeof"):
                        pending.extend(child for _, child in member.children())
        bounds = tuple(size if size is not None else dim for size, dim in zip(shape, dimensions))
        self.program.arrays[node] = ArrayDeclaration(bounds, entries)

    def convert(self, node: c_ast.Node, kind: Type, allow_call: bool = False) -> None:
        """Check an implicit conversion at a store, argument, or return."""
        actual = self.expression(node, allow_call)
        if not compatible(kind, actual):
            reject(node, f"expected {kind.value}, got {actual.value}")
        if actual is CType.MALLOC:
            self.program.allocation_types[node] = kind

    def require_scalar(self, node: c_ast.Node) -> None:
        kind = value_type(self.expression(node))
        if kind not in INTEGER_TYPES and kind not in ELEMENT_TYPES:
            reject(node, "expected a scalar condition")

    def require_integer(self, node: c_ast.Node) -> CType:
        kind = self.expression(node)
        if kind not in INTEGER_TYPES:
            reject(node, "expected an integer operand")
        return kind

    def require_pointer(self, node: c_ast.Node) -> CType:
        kind = value_type(self.expression(node))
        if kind not in ELEMENT_TYPES:
            reject(node, "expected a pointer operand")
        return kind

    def lvalue(self, node: c_ast.Node) -> CType:
        # Assignment can name a local directly or select an element through a pointer.
        if not isinstance(node, (c_ast.ID, c_ast.ArrayRef)) and not (
            isinstance(node, c_ast.UnaryOp) and node.op == "*"
        ):
            reject(node, "expected a variable or heap element")
        if isinstance(node, c_ast.ID) and node.name == "NULL":
            reject(node, "NULL is not assignable")
        kind = self.expression(node)
        if isinstance(kind, ArrayType):
            reject(node, "arrays are not assignable")
        return kind

    def expression(self, node: c_ast.Node, allow_call: bool = False) -> Type:
        # A call is allowed where execution can pause and deliver the whole value.
        kind = self.expression_type(node, allow_call)
        self.program.types[node] = kind
        return kind

    def expression_type(self, node: c_ast.Node, allow_call: bool) -> Type:
        if isinstance(node, c_ast.Constant):
            # Keep literal zero eligible for conversion to a null pointer.
            return CType.ZERO if validate_integer_literal(node) == 0 else CType.INT
        if isinstance(node, c_ast.ID):
            return CType.ZERO if node.name == "NULL" else self.variable(node)
        if isinstance(node, c_ast.ArrayRef):
            base = self.expression(node.name)
            self.require_integer(node.subscript)
            if isinstance(base, ArrayType):
                return base.element if base.rank == 1 else ArrayType(base.element, base.shape[1:])
            if base in ELEMENT_TYPES:
                return ELEMENT_TYPES[base]
            reject(node, "indexing requires an array or pointer")
        if isinstance(node, c_ast.UnaryOp):
            if node.op == "*":
                return ELEMENT_TYPES[self.require_pointer(node.expr)]
            if node.op == "&" and isinstance(node.expr, c_ast.ArrayRef):
                # Only the address of a heap element is exposed by this syntax.
                element = self.expression(node.expr)
                if element in POINTER_TYPES:
                    return POINTER_TYPES[element]
                reject(node, "taking the address of a whole row is unsupported")
            if node.op in ("+", "-"):
                kind = self.require_integer(node.expr)
                return CType.SIZE if kind is CType.SIZE else CType.INT
            if node.op == "!":
                self.require_scalar(node.expr)
                return CType.INT
            if node.op == "sizeof":
                kind = (declaration_type(node.expr) if isinstance(node.expr, c_ast.Typename)
                        else self.expression(node.expr))
                if kind is CType.VOID:
                    reject(node, "sizeof requires a scalar or array type")
                self.program.sizeof_types[node] = kind
                return CType.SIZE
        if isinstance(node, c_ast.BinaryOp):
            if node.op in INTEGER_OPERATORS:
                left = self.require_integer(node.left)
                right = self.require_integer(node.right)
                if node.op in ARITHMETIC_OPERATORS | {"/", "%"} and CType.SIZE in (left, right):
                    return CType.SIZE
                return CType.INT
            if node.op in ("&&", "||"):
                # Short-circuiting affects execution. The frontend checks both operands.
                self.require_scalar(node.left)
                self.require_scalar(node.right)
                return CType.INT
            if node.op in ("==", "!="):
                # Check both directions so null pointer constants work on either side.
                left = value_type(self.expression(node.left))
                right = value_type(self.expression(node.right))
                if left is CType.VOID or right is CType.VOID:
                    reject(node, "cannot compare void expressions")
                if isinstance(left, ArrayType) or isinstance(right, ArrayType):
                    reject(node, "comparisons of pointers to rows are unsupported")
                if compatible(left, right) or compatible(right, left):
                    return CType.INT
                reject(node, "comparison requires compatible types")
        if allow_call and isinstance(node, c_ast.FuncCall):
            return self.call(node)
        if isinstance(node, c_ast.Cast):
            kind = declaration_type(node.to_type)
            call = call_expression(node)
            if (allow_call and kind in ELEMENT_TYPES and call is not None
                    and isinstance(call.name, c_ast.ID) and call.name.name == "malloc"):
                self.convert(call, kind, allow_call=True)
                return kind
            if kind in (CType.INT, *CHAR_TYPES):
                self.require_integer(node.expr)
                return kind
        reject(node, f"unsupported expression {type(node).__name__}")

    def call(self, node: c_ast.FuncCall) -> CType:
        if not isinstance(node.name, c_ast.ID):
            reject(node, "expected a direct call")
        name = node.name.name
        # A local can hide a function name, even when the function has a definition.
        if any(name in scope for scope in self.scopes):
            reject(node, f"{name!r} refers to a local variable")
        args = arguments(node)
        if name == "malloc":
            if len(args) != 1:
                reject(node, "malloc requires one size argument")
            self.require_integer(args[0])
            self.program.allocation_types.setdefault(node, CType.POINTER)
            return CType.MALLOC
        if name == "free":
            if len(args) != 1:
                reject(node, "free requires one pointer")
            kind = value_type(self.expression(args[0]))
            if kind not in ELEMENT_TYPES and kind is not CType.ZERO:
                reject(node, "free requires a pointer")
            return CType.VOID
        function = self.program.functions.get(name)
        # A visible prototype is enough for type checking. Execution also needs a body.
        if name not in self.visible or function is None:
            reject(node, f"{name!r} requires a visible declaration and a definition")
        if len(args) != len(function.parameters):
            reject(node, f"wrong number of arguments to {name}")
        for argument, (_, kind) in zip(args, function.parameters):
            self.convert(argument, kind)
        self.calls[self.current].add(name)
        return function.result

