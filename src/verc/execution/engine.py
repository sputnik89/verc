"""Drive depth-first symbolic execution of a validated program."""

from dataclasses import replace

from pycparser import c_ast
import z3

from ..diagnostics import FoundViolation, Result
from ..program.heap import allocate, is_allocation_base, release
from ..program.model import (
    CHAR_TYPES, ELEMENT_TYPES, CType, Program, Type, arguments, byte_width, call_expression,
)
from ..program.semantics import int_range
from ..program.values import NULL, Pointer, Value, convert, pointer, truth, unsigned_size
from ..smt.solver import QuerySolver
from .arrays import declare_array
from .checks import PathChecks
from .expressions import ExpressionEvaluator
from .state import Deliver, Destination, EndScope, Frame, Loop, LoopEnd, State


_LOOP_NAMES = {c_ast.While: "while", c_ast.For: "for", c_ast.DoWhile: "do-while"}


class Executor:
    def __init__(self, program: Program, loop_bound: int, recursion_bound: int, timeout_ms: int,
                 solver_mode: str = "baseline"):
        self.program = program
        self.loop_bound = loop_bound
        self.recursion_bound = recursion_bound
        # Give each entry parameter a solver symbol and keep its C name for reports.
        self.inputs = {
            name: z3.Int(f"input_{index}")
            for index, (name, _) in enumerate(program.functions[program.entry].parameters)
        }

        # All paths in this run contribute to the same solver metrics and verdict.
        self.solver = QuerySolver(timeout_ms, solver_mode)
        self.checks = PathChecks(self.solver, self.inputs)
        self.expressions = ExpressionEvaluator(self.checks, program)

    def run(self) -> Result:
        """Explore the worklist until it empties or a counterexample ends the search."""
        # Z3 integers are unbounded. Constrain each input to the range of its C type.
        constraints = []
        for name, kind in self.program.functions[self.program.entry].parameters:
            value = self.inputs[name]
            if kind in CHAR_TYPES:
                low, high = (0, 255) if kind is CType.UNSIGNED_CHAR else (-128, 127)
                constraints.append(z3.And(low <= value, value <= high))
            else:
                constraints.append(int_range(value))
        # The entry starts with one frame and an empty heap.
        frame = self.frame_for(self.program.entry, tuple(self.inputs.values()))
        node = self.program.functions[self.program.entry].definition.decl
        initial = State((frame,), {}, tuple(constraints)).record(node, f"enter {frame.name}")
        worklist = [initial]
        violation = None
        try:
            while worklist:
                state = worklist.pop()
                successors = list(self.step(state))
                # Push in reverse so the first successor is the next one popped.
                worklist.extend(reversed(successors))
        except FoundViolation as finding:
            violation = finding.violation

        # One concrete witness settles the verdict even if another path was cut off.
        if violation is not None:
            status = "UNSAFE"
        elif self.checks.incomplete:
            status = "INCOMPLETE"
        else:
            status = "SAFE"
        return Result(
            status, violation, tuple(self.checks.incomplete), self.solver.calls, self.solver.seconds,
            self.solver.mode, self.solver.cache_hits,
        )

    def frame_for(self, name: str, values: tuple[Value, ...], target: Destination = None) -> Frame:
        function = self.program.functions[name]
        # Parameters are local bindings. A copied pointer still names the same heap object.
        parameters = {param: value for (param, _), value in zip(function.parameters, values)}
        return Frame(name, (parameters,), tuple(function.definition.body.block_items or []), target)

    def step(self, state: State):
        """Advance one pending instruction and yield the paths that can continue."""
        frame = state.frame
        if not frame.pending:
            # A void function can fall through. C gives int main an implicit return of zero.
            # A missing return from another non-void function leaves this path incomplete.
            function = self.program.functions[frame.name]
            if function.result is CType.VOID:
                yield from self.return_value(state, function.definition, None)
            elif frame.name == "main" and function.result is CType.INT:
                yield from self.return_value(state, function.definition, z3.IntVal(0))
            else:
                self.checks.note(function.definition, f"reached the end of non-void function {frame.name}")
            return

        # Remove the current instruction before it schedules anything new.
        node = frame.pending[0]
        state = state.with_frame(replace(frame, pending=frame.pending[1:]))
        if isinstance(node, c_ast.Compound):
            # Run the block in a fresh scope, then drop its locals before resuming.
            state = state.with_frame(replace(state.frame, scopes=(*frame.scopes, {})))
            yield state.prepend(*(node.block_items or []), EndScope())
        elif isinstance(node, EndScope):
            # Popping this scope reveals any outer bindings it shadowed.
            yield self.end_scope(state)
        elif isinstance(node, c_ast.Decl):
            if node in self.program.arrays:
                yield from declare_array(state, node, self.program, self.expressions)
                return
            # The name is already in scope while its initializer runs.
            # None marks it as uninitialized until it gets a value.
            state = state.with_frame(state.frame.bind(node.name, None, declare=True))
            if node.init is None:
                yield state
            else:
                yield from self.evaluate_into(state, node.init, node)
        elif isinstance(node, c_ast.Assignment):
            # Resolve the right-hand side before delivering it to a local or heap element.
            if node.op == "=":
                yield from self.evaluate_into(state, node.rvalue, node.lvalue)
            else:
                yield from self.compound_assignment(state, node)
        elif isinstance(node, c_ast.UnaryOp) and node.op in ("++", "--", "p++", "p--"):
            # Standalone ++ and -- use the same update in prefix and postfix form.
            delta = 1 if node.op in ("++", "p++") else -1
            for read, value in self.expressions.evaluate(state, node.expr):
                for safe, updated in self.checks.checked_int(read, value + delta, node):
                    yield from self.deliver(safe, node.expr, updated)
        elif isinstance(node, c_ast.If):
            # The guard can itself branch. Split each resulting state on its guard value.
            for evaluated, value in self.expressions.evaluate(state, node.cond):
                for branch, taken in self.checks.split(evaluated, truth(value), node.cond):
                    branch = branch.record(node, f"if {'true' if taken else 'false'}")
                    body = node.iftrue if taken else node.iffalse
                    yield branch.prepend(body) if body is not None else branch
        elif isinstance(node, c_ast.For):
            # A for initializer owns a scope that lasts through the whole loop.
            scoped = state.with_frame(replace(state.frame, scopes=(*frame.scopes, {})))
            init = (node.init,) if node.init is not None else ()
            yield scoped.prepend(*init, Loop(node, 0), EndScope())
        elif isinstance(node, (c_ast.While, c_ast.DoWhile)):
            yield state.prepend(Loop(node, 0))
        elif isinstance(node, Loop):
            yield from self.loop(state, node)
        elif isinstance(node, LoopEnd):
            loop = node.next_test.node
            update = (loop.next,) if isinstance(loop, c_ast.For) and loop.next is not None else ()
            yield state.prepend(*update, node.next_test)
        elif isinstance(node, (c_ast.Break, c_ast.Continue)):
            yield self.jump_loop(state, node)
        elif isinstance(node, c_ast.DeclList):
            yield state.prepend(*node.decls)
        elif isinstance(node, c_ast.ExprList):
            yield state.prepend(*node.exprs)
        elif isinstance(node, c_ast.Return):
            # A return expression may call another function before this frame can unwind.
            if node.expr is None:
                yield from self.return_value(state, node, None)
            else:
                yield from self.evaluate_into(state, node.expr, node)
        elif isinstance(node, c_ast.FuncCall):
            # A standalone call keeps its heap effects and discards its result.
            yield from self.evaluate_into(state, node, None)
        elif isinstance(node, Deliver):
            # Apply the result now that the caller is back on top of the stack.
            yield from self.deliver(state, node.target, node.value)
        elif isinstance(node, c_ast.EmptyStatement):
            # A bare semicolon leaves the path ready for its next instruction.
            yield state
        elif isinstance(node, c_ast.Node) and node in self.program.types:
            # For clauses can evaluate a value and discard it.
            yield from self.evaluate_into(state, node, None)
        else:
            raise AssertionError(f"unexpected instruction {node!r}")

    def loop(self, state: State, test: Loop):
        node = test.node
        label = _LOOP_NAMES[type(node)]
        first_do_iteration = isinstance(node, c_ast.DoWhile) and test.iterations == 0
        if node.cond is None or first_do_iteration:
            # A missing guard is true, as is the initial entry into a do-while body.
            conditions = ((state, z3.IntVal(1)),)
        else:
            conditions = self.expressions.evaluate(state, node.cond)
        condition_node = node.cond if node.cond is not None else node
        for evaluated, value in conditions:
            for branch, taken in self.checks.split(evaluated, truth(value), condition_node):
                # A false guard can still end the loop at the iteration limit.
                if not taken:
                    yield branch.record(node, f"{label} exit")
                elif test.iterations == self.loop_bound:
                    # A true guard at the limit leaves a feasible iteration unexplored.
                    self.checks.note(node, f"loop bound {self.loop_bound} reached")
                else:
                    # Schedule the guard after the body so it sees the body's updates.
                    branch = branch.record(node, f"{label} iteration {test.iterations + 1}")
                    yield branch.prepend(node.stmt, LoopEnd(Loop(node, test.iterations + 1)))

    def end_scope(self, state: State) -> State:
        frame = state.frame
        expired = state.expire_arrays(frame.scopes[-1:])
        return expired.with_frame(replace(frame, scopes=frame.scopes[:-1]))

    def jump_loop(self, state: State, node: c_ast.Break | c_ast.Continue) -> State:
        pending = state.frame.pending
        # Skip the rest of the nearest body, unwinding any scopes entered inside it.
        for index, instruction in enumerate(pending):
            if isinstance(instruction, EndScope):
                state = self.end_scope(state)
            if isinstance(instruction, LoopEnd):
                keep_from = index if isinstance(node, c_ast.Continue) else index + 1
                jumped = state.with_frame(replace(state.frame, pending=pending[keep_from:]))
                return jumped.record(node, "continue" if keep_from == index else "break")
        raise AssertionError("loop jump lacks a pending loop")

    def compound_assignment(self, state: State, node: c_ast.Assignment):
        unsigned = self.program.types[node.rvalue] is CType.SIZE
        source = CType.SIZE if unsigned else CType.INT
        for read, left in self.expressions.evaluate(state, node.lvalue):
            for evaluated, right in self.expressions.evaluate(read, node.rvalue):
                for safe, value in self.expressions.integer_result(
                    evaluated, node, node.op[0], left, right, unsigned=unsigned,
                ):
                    yield from self.deliver(safe, node.lvalue, value, source)

    def evaluate_into(self, state: State, node: c_ast.Node, target: Destination):
        # Ordinary expressions produce a value now. A user call saves where it should go.
        call = call_expression(node)
        if call is None:
            for evaluated, value in self.expressions.evaluate(state, node):
                yield from self.deliver(evaluated, target, value, self.program.types[node])
        else:
            yield from self.call(state, call, target)

    def deliver(self, state: State, target: Destination, value: Value, source: Type | None = None):
        """Route a value to the place that needs it after evaluation or a call."""
        if target is None:
            yield state
            return
        value = convert(value, self.program.types[target], source)
        if isinstance(target, c_ast.Return):
            yield from self.return_value(state, target, value)
        elif isinstance(target, (c_ast.Decl, c_ast.ID)):
            yield state.with_frame(state.frame.bind(target.name, value))
        else:
            # Check the destination's address before storing into this path's heap.
            for safe, address in self.expressions.heap_address(state, target):
                number, offset = address.allocation, address.offset
                obj = safe.heap[number]
                updated = obj.store(offset, value)
                yield safe.with_allocation(number, updated).record(
                    target, f"write allocation #{number}", (("index", offset), ("value", value)),
                )

    def return_value(self, state: State, node: c_ast.Node, value: Value):
        frame = state.frame
        # Queue the returned value in the caller's frame and keep the callee's heap updates.
        # Returning from the entry function ends the path.
        if len(state.frames) > 1:
            expired = state.expire_arrays(frame.scopes)
            caller = replace(expired, frames=state.frames[:-1]).record(node, f"return from {frame.name}")
            yield caller.prepend(Deliver(frame.return_to, value))

    def call(self, state: State, node: c_ast.FuncCall, target: Destination):
        name = node.name.name
        if name == "malloc":
            element = ELEMENT_TYPES[self.program.allocation_types[node]]
            for evaluated, size in self.expressions.evaluate(state, arguments(node)[0]):
                # The byte count is a size_t. Only complete elements can be accessed.
                length = z3.simplify(unsigned_size(size) / byte_width(element))
                heap, address = allocate(evaluated.heap, length)
                if z3.is_int_value(length):
                    action = f"malloc returned allocation #{address.allocation} ({length} {element.value} elements)"
                    allocated = replace(evaluated, heap=heap).record(node, action)
                else:
                    allocated = replace(evaluated, heap=heap).record(
                        node, f"malloc returned allocation #{address.allocation}", (("length", length),),
                    )
                yield from self.deliver(allocated, target, address)
                yield from self.deliver(evaluated.record(node, "malloc returned NULL"), target, NULL)
            return

        # An argument can branch, so keep each partial argument list with its path.
        possibilities = [(state, ())]
        args = arguments(node)
        for argument in args:
            possibilities = [
                (evaluated, (*values, value))
                for partial, values in possibilities
                for evaluated, value in self.expressions.evaluate(partial, argument)
            ]
        for evaluated, values in possibilities:
            if name == "free":
                yield from self.free(evaluated, node, pointer(values[0]))
            elif sum(frame.name == name for frame in evaluated.frames) > self.recursion_bound:
                # The active frames include the first call, so the test uses >.
                self.checks.note(node, f"recursion bound {self.recursion_bound} reached for {name}")
            else:
                # Add a call frame to this path while keeping its heap and constraints.
                parameters = self.program.functions[name].parameters
                converted = tuple(
                    convert(value, kind, self.program.types[argument])
                    for (_, kind), argument, value in zip(parameters, args, values)
                )
                frame = self.frame_for(name, converted, target)
                entered = evaluated.record(node, f"call {name}")
                yield replace(entered, frames=(*entered.frames, frame))

    def free(self, state: State, node: c_ast.FuncCall, address: Pointer):
        number = address.allocation
        if number is None:
            # free(NULL) is legal and leaves every allocation as it was.
            yield state.record(node, "free(NULL)")
            return

        obj = state.heap[number]
        details = (("allocation", z3.IntVal(number)), ("offset", address.offset))
        # An interior pointer can be valid for a read and still be invalid for free.
        base = self.checks.require(
            state, z3.And(obj.dynamic, is_allocation_base(address)), node, "invalid-free",
            violation=True, details=details,
        )
        if base is None:
            return
        # A base pointer stays in the model after free, so liveness catches a second free.
        live = self.checks.require(
            base, z3.BoolVal(obj.live), node, "double-free", violation=True, details=details,
        )
        if live is not None:
            yield live.with_allocation(number, release(obj)).record(
                node, f"free allocation #{number}",
            )
