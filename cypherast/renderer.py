"""IR -> Cypher text renderer (openCypher Style Guide formatting)."""

from __future__ import annotations

from cypherast import ast as a
from cypherast.errors import CompatibilityError

# Higher binds tighter. Matches ``Parser.parse_or`` … ``parse_unary``.
# Unlisted nodes are primaries and never need parentheses.
_PREC: dict[type[a.AstNode], int] = {
    a.Or: 1,
    a.Xor: 2,
    a.And: 3,
    a.Not: 4,
    a.EQ: 5,
    a.NEQ: 5,
    a.LT: 5,
    a.LTE: 5,
    a.GT: 5,
    a.GTE: 5,
    a.RegexMatch: 5,
    a.StartsWith: 5,
    a.EndsWith: 5,
    a.Contains: 5,
    a.In: 5,
    a.IsNull: 5,
    a.Add: 6,
    a.Sub: 6,
    a.Mul: 7,
    a.Div: 7,
    a.Mod: 7,
    a.Pow: 8,
    a.Neg: 9,
}
# ``^`` and prefix ``NOT`` / ``-`` recurse on the right. Everything else is left-assoc.
_RIGHT_ASSOC = frozenset({a.Pow, a.Not, a.Neg})


class Renderer:
    """Base renderer. Dialects subclass and override unsupported nodes."""

    dialect_name: str = "opencypher"
    unsupported: set[type[a.AstNode]] = {
        a.Next,
        a.Insert,
        a.CreateGraphType,
        a.GraphTypeRef,
        a.SessionCommand,
        a.TransactionCommand,
        a.BindingTable,
        a.ValueTable,
        a.Use,
        a.QuantifiedPath,
    }

    @staticmethod
    def _identifier(name: object) -> str:
        text = str(name)
        if text and (text[0].isalpha() or text[0] == "_") and all(
            ch.isalnum() or ch == "_" for ch in text[1:]
        ):
            return text
        return f"`{text.replace('`', '``')}`"

    def generate(self, node: a.AstNode, pretty: bool = False) -> str:
        self._pretty = pretty
        self._indent = 0
        return self.dispatch(node)

    def dispatch(self, node: a.AstNode | None) -> str:
        if node is None:
            return ""
        typ = type(node)
        if typ in self.unsupported:
            raise CompatibilityError(
                f"{typ.__name__} is not supported by dialect {self.dialect_name!r}",
                code="CG1401",
                hint=f"Target dialect '{self.dialect_name}' cannot express {typ.__name__}",
            )
        method = getattr(self, f"render_{typ.__name__}", None)
        if method is None:
            raise CompatibilityError(
                f"No renderer for {typ.__name__}",
                code="CG1401",
            )
        return str(method(node))

    # --- top-level --------------------------------------------------------

    def render_Cypher(self, node: a.Cypher) -> str:
        body = self.dispatch(node.this)
        if node.version is not None:
            prefix = f"CYPHER {node.version}"
            sep = "\n" if self._pretty else " "
            return prefix + sep + body
        return body

    def render_Query(self, node: a.Query) -> str:
        sep = "\n" if self._pretty else " "
        return sep.join(self.dispatch(c) for c in node.clauses)

    def render_Union(self, node: a.Union) -> str:
        kw = "UNION" if node.distinct else "UNION ALL"
        sep = f"\n{kw}\n" if self._pretty else f" {kw} "
        return self.dispatch(node.this) + sep + self.dispatch(node.expression)

    def render_Next(self, node: a.Next) -> str:
        sep = "\nNEXT\n" if self._pretty else " NEXT "
        return self.dispatch(node.this) + sep + self.dispatch(node.expression)

    # --- clauses ----------------------------------------------------------

    def render_Match(self, node: a.Match) -> str:
        parts = []
        if node.optional:
            parts.append("OPTIONAL MATCH")
        else:
            parts.append("MATCH")
        parts.append(self.dispatch(node.pattern))
        body = " ".join(parts)
        if node.search:
            sep = "\n" if self._pretty else " "
            body += sep + self.dispatch(node.search)
        if node.hints:
            sep = "\n" if self._pretty else " "
            body += sep + sep.join(node.hints)
        if node.where:
            sep = "\n" if self._pretty else " "
            body += sep + self.dispatch(node.where)
        return body

    def render_Where(self, node: a.Where) -> str:
        return f"WHERE {self.dispatch(node.this)}"

    def render_With(self, node: a.With) -> str:
        parts = ["WITH"]
        if node.distinct:
            parts.append("DISTINCT")
        parts.append(self._proj_list(node.expressions))
        body = " ".join(parts)
        body += self._group_by(node)
        body += self._tail(node)
        if node.where:
            sep = "\n" if self._pretty else " "
            body += sep + self.dispatch(node.where)
        return body

    def render_Return(self, node: a.Return) -> str:
        parts = ["RETURN"]
        if node.distinct:
            parts.append("DISTINCT")
        parts.append(self._proj_list(node.expressions))
        body = " ".join(parts)
        body += self._group_by(node)
        body += self._tail(node)
        return body

    def _group_by(self, node: a.AstNode) -> str:
        """GROUP BY sits between the projections and the ORDER BY / SKIP / LIMIT tail."""
        group_by = getattr(node, "group_by", None)
        if not group_by:
            return ""
        sep = "\n" if self._pretty else " "
        return sep + self.dispatch(group_by)

    def _tail(self, node: a.AstNode) -> str:
        bits: list[str] = []
        if getattr(node, "order", None):
            bits.append(self.dispatch(node.order))
        if getattr(node, "skip", None):
            bits.append(self.dispatch(node.skip))
        if getattr(node, "limit", None):
            bits.append(self.dispatch(node.limit))
        if not bits:
            return ""
        sep = "\n" if self._pretty else " "
        return sep + sep.join(bits)

    def _proj_list(self, exprs: list[a.AstNode]) -> str:
        return ", ".join(self.dispatch(e) for e in exprs)

    def render_Unwind(self, node: a.Unwind) -> str:
        return f"UNWIND {self.dispatch(node.expression)} AS {self.dispatch(node.alias)}"

    def render_For(self, node: a.For) -> str:
        return f"FOR {self.dispatch(node.alias)} IN {self.dispatch(node.expression)}"

    def render_Order(self, node: a.Order) -> str:
        return "ORDER BY " + ", ".join(self.dispatch(e) for e in node.expressions)

    def render_Ordered(self, node: a.Ordered) -> str:
        s = self.dispatch(node.this)
        if node.desc:
            s = f"{s} DESC"
        if node.nulls:
            s = f"{s} NULLS {node.nulls}"
        return s

    def render_Skip(self, node: a.Skip) -> str:
        return f"SKIP {self.dispatch(node.this)}"

    def render_Limit(self, node: a.Limit) -> str:
        return f"LIMIT {self.dispatch(node.this)}"

    def render_Create(self, node: a.Create) -> str:
        return f"CREATE {self.dispatch(node.pattern)}"

    def render_Insert(self, node: a.Insert) -> str:
        return f"INSERT {self.dispatch(node.pattern)}"

    def render_Merge(self, node: a.Merge) -> str:
        body = f"MERGE {self.dispatch(node.pattern)}"
        if node.actions:
            sep = "\n" if self._pretty else " "
            for action in node.actions:
                body += sep + self.dispatch(action)
        return body

    def render_OnCreate(self, node: a.OnCreate) -> str:
        return "ON CREATE " + " ".join(self.dispatch(x) for x in node.actions)

    def render_OnMatch(self, node: a.OnMatch) -> str:
        return "ON MATCH " + " ".join(self.dispatch(x) for x in node.actions)

    def render_Set(self, node: a.Set) -> str:
        return "SET " + ", ".join(self.dispatch(i) for i in node.items)

    def render_SetItem(self, node: a.SetItem) -> str:
        if isinstance(node.this, a.NodePattern):
            parts: list[str] = []
            if node.this.variable:
                parts.append(self.dispatch(node.this.variable))
            if node.this.labels:
                parts.append(self.dispatch(node.this.labels))
            return "".join(parts)
        op = node.op or "="
        return f"{self.dispatch(node.this)} {op} {self.dispatch(node.expression)}"

    def render_Delete(self, node: a.Delete) -> str:
        kw = "DETACH DELETE" if node.detach else "DELETE"
        return f"{kw} " + ", ".join(self.dispatch(e) for e in node.expressions)

    def render_Remove(self, node: a.Remove) -> str:
        return "REMOVE " + ", ".join(self.dispatch(i) for i in node.items)

    def render_RemoveLabels(self, node: a.RemoveLabels) -> str:
        return f"{self.dispatch(node.this)}{self.dispatch(node.labels)}"

    def render_Foreach(self, node: a.Foreach) -> str:
        body = " ".join(self.dispatch(c) for c in node.clauses)
        return (
            f"FOREACH ({self.dispatch(node.variable)} IN {self.dispatch(node.expression)} | {body})"
        )

    def render_CallSubquery(self, node: a.CallSubquery) -> str:
        prefix = "OPTIONAL " if node.optional else ""
        vars_part = ""
        if node.variables is not None:
            if isinstance(node.variables, list):
                vars_part = "(" + ", ".join(self.dispatch(v) for v in node.variables) + ") "
            elif isinstance(node.variables, a.Star):
                vars_part = "(*) "
        body = f"{prefix}CALL {vars_part}{{ {self.dispatch(node.query)} }}"
        if node.in_transactions:
            body += " IN TRANSACTIONS"
            if node.transaction_rows is not None:
                rows = self.dispatch(node.transaction_rows)
                body += f" OF {rows} ROWS"
        return body

    def render_Filter(self, node: a.Filter) -> str:
        parts = [
            f"{self.dispatch(item.variable)} WHERE {self.dispatch(item.predicate)}"
            for item in (node.items or [])
        ]
        return "FILTER (" + ", ".join(parts) + ")"

    def render_GroupBy(self, node: a.GroupBy) -> str:
        return "GROUP BY " + ", ".join(self.dispatch(e) for e in node.expressions)

    def render_Let(self, node: a.Let) -> str:
        parts: list[str] = []
        for item in node.items or []:
            if isinstance(item, a.Alias):
                parts.append(f"{self.dispatch(item.alias)} = {self.dispatch(item.this)}")
            else:
                parts.append(self.dispatch(item))
        return "LET " + ", ".join(parts)

    def render_LoadCsv(self, node: a.LoadCsv) -> str:
        hdr = " WITH HEADERS" if node.with_headers else ""
        body = f"LOAD CSV{hdr} FROM {self.dispatch(node.url)} AS {self.dispatch(node.alias)}"
        if node.fieldterminator is not None:
            body += f" FIELDTERMINATOR {self.dispatch(node.fieldterminator)}"
        return body

    def render_Search(self, node: a.Search) -> str:
        limit = f" LIMIT {self.dispatch(node.limit)}" if node.limit else ""
        score = f" SCORE AS {self.dispatch(node.score_alias)}" if node.score_alias else ""
        return (
            f"SEARCH {self.dispatch(node.variable)} IN ("
            f"VECTOR INDEX {self.dispatch(node.index_name)} "
            f"FOR {self.dispatch(node.vector_expr)}{limit}){score}"
        )

    def render_WhenBranch(self, node: a.WhenBranch) -> str:
        cond = self.dispatch(node.condition)
        return f"WHEN {cond} THEN {{ {self.dispatch(node.query)} }}"

    def render_WhenQuery(self, node: a.WhenQuery) -> str:
        parts: list[str] = [self.dispatch(branch) for branch in node.branches or []]
        if node.default:
            parts.append(f"ELSE {{ {self.dispatch(node.default)} }}")
        return " ".join(parts)

    def render_AdminStatement(self, node: a.AdminStatement) -> str:
        return str(node.text)

    def render_CallProcedure(self, node: a.CallProcedure) -> str:
        args = ", ".join(self.dispatch(e) for e in (node.expressions or []))
        s = f"CALL {node.name}({args})"
        if node.yield_ is not None:
            s += " " + self.dispatch(node.yield_)
        if node.where is not None:
            s += " " + self.dispatch(node.where)
        return s

    def render_Use(self, node: a.Use) -> str:
        return f"USE {self.dispatch(node.graph)}"

    def render_Yield(self, node: a.Yield) -> str:
        return "YIELD " + self._proj_list(node.expressions)

    def render_Placeholder(self, node: a.Placeholder) -> str:
        return str(node.name or "?")

    # --- patterns ---------------------------------------------------------

    def render_Pattern(self, node: a.Pattern) -> str:
        return ", ".join(self.dispatch(p) for p in node.paths)

    def render_PathPattern(self, node: a.PathPattern) -> str:
        body = "".join(self.dispatch(e) for e in node.elements)
        if node.variable:
            return f"{self.dispatch(node.variable)} = {body}"
        return body

    def render_NodePattern(self, node: a.NodePattern) -> str:
        parts: list[str] = []
        if node.variable:
            parts.append(self.dispatch(node.variable))
        if node.labels:
            parts.append(self.dispatch(node.labels))
        if node.properties:
            parts.append(self.dispatch(node.properties))
        body = "".join(parts)
        if node.where:
            body += f" WHERE {self.dispatch(node.where.this)}"
        return "(" + body + ")"

    def render_RelationshipLambda(self, node: a.RelationshipLambda) -> str:
        rel = self.dispatch(node.relationship)
        inner = self.dispatch(node.node)
        return f"({rel}, {inner} | {self.dispatch(node.expression)})"

    def render_LabelExpression(self, node: a.LabelExpression) -> str:
        if node.expression:
            return f":{node.expression}"
        return "".join(f":{self._identifier(lab)}" for lab in (node.labels or []))

    def render_RelationshipPattern(self, node: a.RelationshipPattern) -> str:
        inner_parts: list[str] = []
        if node.variable:
            inner_parts.append(self.dispatch(node.variable))
        if node.types:
            inner_parts.append(":" + "|".join(self._identifier(t) for t in node.types))
        if node.variable_length:
            star = "*"
            bounds = ""
            if node.min_hops is not None and node.max_hops is not None:
                if node.min_hops == node.max_hops:
                    bounds = str(node.min_hops)
                else:
                    bounds = f"{node.min_hops}..{node.max_hops}"
            elif node.min_hops is not None:
                bounds = f"{node.min_hops}.."
            elif node.max_hops is not None:
                bounds = f"..{node.max_hops}"
            if node.memgraph_quantifier:
                # ``*bfs 1..5`` — the quantifier name needs separating from the bounds.
                star += str(node.memgraph_quantifier)
                star += f" {bounds}" if bounds else ""
            else:
                star += bounds
            # Memgraph order: quantifier, bounds, lambda, then total-weight binding.
            if node.memgraph_weight_expr is not None:
                star += f" {self.dispatch(node.memgraph_weight_expr)}"
            if node.memgraph_total_weight is not None:
                star += f" {self.dispatch(node.memgraph_total_weight)}"
            inner_parts.append(star)
        if node.properties:
            inner_parts.append(self.dispatch(node.properties))
        if node.where:
            inner_parts.append(f" WHERE {self.dispatch(node.where.this)}")
        detail = "".join(inner_parts)
        bracketed = (
            f"[{detail}]"
            if detail or node.variable_length or node.types or node.properties or node.variable
            else ""
        )
        d = node.direction
        if d is a.Direction.OUTGOING:
            return f"-{bracketed}->" if bracketed else "-->"
        if d is a.Direction.INCOMING:
            return f"<-{bracketed}-" if bracketed else "<--"
        return f"-{bracketed}-" if bracketed else "--"

    def render_ShortestPath(self, node: a.ShortestPath) -> str:
        name = "allShortestPaths" if node.all_ else "shortestPath"
        return f"{name}({self.dispatch(node.this)})"

    # --- expressions ------------------------------------------------------

    def render_Alias(self, node: a.Alias) -> str:
        return f"{self.dispatch(node.this)} AS {self.dispatch(node.alias)}"

    def render_Star(self, node: a.Star) -> str:
        return "*"

    def render_Identifier(self, node: a.Identifier) -> str:
        return self._identifier(node.this)

    def render_Property(self, node: a.Property) -> str:
        return f"{self.dispatch(node.this)}.{self._identifier(node.name)}"

    def render_Parameter(self, node: a.Parameter) -> str:
        return f"${node.name}"

    def render_Null(self, node: a.Null) -> str:
        return "null"

    def render_Boolean(self, node: a.Boolean) -> str:
        return "true" if node.this else "false"

    def render_Integer(self, node: a.Integer) -> str:
        return str(node.this)

    def render_Float(self, node: a.Float) -> str:
        return str(node.this)

    def render_String(self, node: a.String) -> str:
        escaped = (
            node.this.replace("\\", "\\\\")
            .replace("'", "\\'")
            .replace("\n", "\\n")
            .replace("\t", "\\t")
        )
        return f"'{escaped}'"

    def render_List(self, node: a.List) -> str:
        return "[" + ", ".join(self.dispatch(e) for e in node.expressions) + "]"

    def render_ListSubscript(self, node: a.ListSubscript) -> str:
        return f"{self.dispatch(node.this)}[{self.dispatch(node.index)}]"

    def render_ListSlice(self, node: a.ListSlice) -> str:
        start = "" if node.start is None else self.dispatch(node.start)
        end = "" if node.end is None else self.dispatch(node.end)
        return f"{self.dispatch(node.this)}[{start}..{end}]"

    def render_LabelPredicate(self, node: a.LabelPredicate) -> str:
        return f"{self.dispatch(node.this)}{self.dispatch(node.labels)}"

    def render_PatternPredicate(self, node: a.PatternPredicate) -> str:
        body = self.dispatch(node.pattern)
        if isinstance(node.pattern, (a.Query, a.Union, a.Cypher)):
            text = f"EXISTS {{ {body} }}"
            return f"NOT {text}" if node.not_ else text
        if isinstance(node.pattern, a.PathPattern):
            # Keep openCypher pattern-predicate form. Do NOT wrap NOT-patterns as
            # EXISTS(...) — engines (incl. PuppyGraph) reject that / lack exists().
            if node.not_:
                return f"NOT ({body})"
            return f"EXISTS ({body})"
        return f"NOT {body}" if node.not_ else body

    def render_QuantifiedPath(self, node: a.QuantifiedPath) -> str:
        body = self.dispatch(node.this)
        lo = "" if node.min_hops is None else str(node.min_hops)
        hi = "" if node.max_hops is None else str(node.max_hops)
        return f"({body}){{{lo},{hi}}}"

    def render_Map(self, node: a.Map) -> str:
        parts = [f"{k}: {self.dispatch(v)}" for k, v in node.entries]
        return "{" + ", ".join(parts) + "}"

    def render_MapProjection(self, node: a.MapProjection) -> str:
        parts: list[str] = []
        for e in node.entries:
            if isinstance(e, a.Star):
                parts.append(".*")
            elif isinstance(e, a.PropertySelector):
                parts.append(f".{e.name}")
            elif isinstance(e, tuple):
                parts.append(f"{e[0]}: {self.dispatch(e[1])}")
            else:
                parts.append(str(e))
        return f"{self.dispatch(node.this)}{{{', '.join(parts)}}}"

    def _needs_paren(self, child: a.AstNode, parent: a.AstNode, *, side: str) -> bool:
        """True when ``child`` would re-parse under a different parent without parens."""
        child_prec = _PREC.get(type(child))
        parent_prec = _PREC.get(type(parent))
        if child_prec is None or parent_prec is None or child_prec > parent_prec:
            return False
        if child_prec < parent_prec:
            return True
        # Same precedence: parenthesize the side associativity would regroup.
        if type(parent) in _RIGHT_ASSOC:
            return side == "left"
        return side == "right"

    def _operand(self, child: a.AstNode, parent: a.AstNode, *, side: str) -> str:
        text = self.dispatch(child)
        if self._needs_paren(child, parent, side=side):
            return f"({text})"
        return text

    def _bin(self, node: a.Binary, op: str) -> str:
        left = self._operand(node.this, node, side="left")
        right = self._operand(node.expression, node, side="right")
        return f"{left} {op} {right}"

    def render_Add(self, node: a.Add) -> str:
        return self._bin(node, "+")

    def render_Sub(self, node: a.Sub) -> str:
        return self._bin(node, "-")

    def render_Mul(self, node: a.Mul) -> str:
        return self._bin(node, "*")

    def render_Div(self, node: a.Div) -> str:
        return self._bin(node, "/")

    def render_Mod(self, node: a.Mod) -> str:
        return self._bin(node, "%")

    def render_Pow(self, node: a.Pow) -> str:
        return self._bin(node, "^")

    def render_EQ(self, node: a.EQ) -> str:
        return self._bin(node, "=")

    def render_NEQ(self, node: a.NEQ) -> str:
        return self._bin(node, "<>")

    def render_LT(self, node: a.LT) -> str:
        return self._bin(node, "<")

    def render_LTE(self, node: a.LTE) -> str:
        return self._bin(node, "<=")

    def render_GT(self, node: a.GT) -> str:
        return self._bin(node, ">")

    def render_GTE(self, node: a.GTE) -> str:
        return self._bin(node, ">=")

    def render_And(self, node: a.And) -> str:
        return self._bin(node, "AND")

    def render_Or(self, node: a.Or) -> str:
        return self._bin(node, "OR")

    def render_Xor(self, node: a.Xor) -> str:
        return self._bin(node, "XOR")

    def render_In(self, node: a.In) -> str:
        return self._bin(node, "IN")

    def render_StartsWith(self, node: a.StartsWith) -> str:
        return self._bin(node, "STARTS WITH")

    def render_EndsWith(self, node: a.EndsWith) -> str:
        return self._bin(node, "ENDS WITH")

    def render_Contains(self, node: a.Contains) -> str:
        return self._bin(node, "CONTAINS")

    def render_RegexMatch(self, node: a.RegexMatch) -> str:
        return self._bin(node, "=~")

    def render_Not(self, node: a.Not) -> str:
        return f"NOT {self._operand(node.this, node, side='right')}"

    def render_Neg(self, node: a.Neg) -> str:
        return f"-{self._operand(node.this, node, side='right')}"

    def render_IsNull(self, node: a.IsNull) -> str:
        return f"{self._operand(node.this, node, side='left')} IS{' NOT' if node.not_ else ''} NULL"

    def render_FunctionCall(self, node: a.FunctionCall) -> str:
        distinct = "DISTINCT " if node.distinct else ""
        args = ", ".join(self.dispatch(e) for e in node.expressions)
        return f"{node.name}({distinct}{args})"

    def render_Coalesce(self, node: a.Coalesce) -> str:
        args = ", ".join(self.dispatch(e) for e in node.expressions)
        return f"coalesce({args})"

    def render_Case(self, node: a.Case) -> str:
        parts = ["CASE"]
        if node.this:
            parts.append(self.dispatch(node.this))
        for cond, then in node.ifs:
            parts.append(f"WHEN {self.dispatch(cond)} THEN {self.dispatch(then)}")
        if node.default:
            parts.append(f"ELSE {self.dispatch(node.default)}")
        parts.append("END")
        return " ".join(parts)

    def render_ListComprehension(self, node: a.ListComprehension) -> str:
        body = f"{self.dispatch(node.variable)} IN {self.dispatch(node.source)}"
        if node.where:
            body += f" WHERE {self.dispatch(node.where)}"
        if node.projection:
            body += f" | {self.dispatch(node.projection)}"
        return f"[{body}]"

    def render_Quantifier(self, node: a.Quantifier) -> str:
        body = f"{self.dispatch(node.variable)} IN {self.dispatch(node.source)}"
        if node.where:
            body += f" WHERE {self.dispatch(node.where)}"
        return f"{node.name}({body})"

    def render_ListLambda(self, node: a.ListLambda) -> str:
        variable = self.dispatch(node.variable)
        source = self.dispatch(node.source)
        expression = self.dispatch(node.expression)
        if node.name == "reduce":
            accumulator = self.dispatch(node.accumulator)
            initial = self.dispatch(node.initial)
            return (
                f"reduce({accumulator} = {initial}, {variable} IN {source} | "
                f"{expression})"
            )
        separator = " WHERE " if node.name == "filter" else " | "
        return f"{node.name}({variable} IN {source}{separator}{expression})"

    def render_CountSubquery(self, node: a.CountSubquery) -> str:
        return f"COUNT {{ {self.dispatch(node.query)} }}"

    def render_PatternComprehension(self, node: a.PatternComprehension) -> str:
        prefix = f"{self.dispatch(node.variable)} = " if node.variable else ""
        body = self.dispatch(node.pattern)
        if node.where:
            body += f" WHERE {self.dispatch(node.where.this if isinstance(node.where, a.Where) else node.where)}"
        body += f" | {self.dispatch(node.projection)}"
        return f"[{prefix}{body}]"
