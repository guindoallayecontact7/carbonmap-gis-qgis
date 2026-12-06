# -*- coding: utf-8 -*-
"""Allometric equations for tree above-ground biomass (AGB).

Units: D = diameter at breast height (cm), H = total height (m),
rho = wood density (g/cm3), E = environmental stress index (Chave 2014).
Every equation returns AGB in kg of dry matter per tree.

Custom equations are evaluated with a restricted AST evaluator: only
arithmetic, the variables D, H, rho, E and the functions exp, log, log10,
sqrt, pow are allowed (no attribute access, no calls to anything else).
"""

import ast
import math

import numpy as np


def chave2014_eq4(D, H, rho):
    """Chave et al. 2014 (Global Change Biology 20:3177), eq. 4, with height.

    AGB = 0.0673 x (rho D^2 H)^0.976
    """
    D, H, rho = _arr(D), _arr(H), _arr(rho)
    return 0.0673 * np.power(rho * D * D * H, 0.976)


def chave2014_eq7(D, rho, E):
    """Chave et al. 2014, eq. 7, without height (uses stress index E).

    AGB = exp(-1.803 - 0.976 E + 0.976 ln(rho) + 2.673 ln(D) - 0.0299 ln(D)^2)
    """
    D, rho, E = _arr(D), _arr(rho), _arr(E)
    lnD = np.log(D)
    return np.exp(-1.803 - 0.976 * E + 0.976 * np.log(rho) + 2.673 * lnD - 0.0299 * lnD * lnD)


def chave2005_dry(D, rho):
    """Chave et al. 2005 (Oecologia 145:87), dry forest, without height."""
    lnD = np.log(_arr(D))
    return _arr(rho) * np.exp(-0.667 + 1.784 * lnD + 0.207 * lnD ** 2 - 0.0281 * lnD ** 3)


def chave2005_moist(D, rho):
    """Chave et al. 2005, moist forest, without height."""
    lnD = np.log(_arr(D))
    return _arr(rho) * np.exp(-1.499 + 2.148 * lnD + 0.207 * lnD ** 2 - 0.0281 * lnD ** 3)


def chave2005_wet(D, rho):
    """Chave et al. 2005, wet forest, without height."""
    lnD = np.log(_arr(D))
    return _arr(rho) * np.exp(-1.239 + 1.980 * lnD + 0.207 * lnD ** 2 - 0.0281 * lnD ** 3)


def chave2005_dry_h(D, H, rho):
    """Chave et al. 2005, dry forest, with height: 0.112 (rho D^2 H)^0.916."""
    return 0.112 * np.power(_arr(rho) * _arr(D) ** 2 * _arr(H), 0.916)


def chave2005_moist_h(D, H, rho):
    """Chave et al. 2005, moist forest, with height: 0.0509 rho D^2 H."""
    return 0.0509 * _arr(rho) * _arr(D) ** 2 * _arr(H)


def chave2005_wet_h(D, H, rho):
    """Chave et al. 2005, wet forest, with height: 0.0776 (rho D^2 H)^0.940."""
    return 0.0776 * np.power(_arr(rho) * _arr(D) ** 2 * _arr(H), 0.940)


# id -> (function, needed variables, label, reference)
EQUATIONS = {
    "chave2014_h": (chave2014_eq4, ("D", "H", "rho"), "Chave 2014 pantropicale avec hauteur (éq. 4)",
                    "Chave et al. 2014, Global Change Biology 20:3177-3190"),
    "chave2014_e": (chave2014_eq7, ("D", "rho", "E"), "Chave 2014 pantropicale sans hauteur, indice E (éq. 7)",
                    "Chave et al. 2014, Global Change Biology 20:3177-3190"),
    "chave2005_dry": (chave2005_dry, ("D", "rho"), "Chave 2005 forêt sèche sans hauteur",
                      "Chave et al. 2005, Oecologia 145:87-99"),
    "chave2005_moist": (chave2005_moist, ("D", "rho"), "Chave 2005 forêt humide sans hauteur",
                        "Chave et al. 2005, Oecologia 145:87-99"),
    "chave2005_wet": (chave2005_wet, ("D", "rho"), "Chave 2005 forêt très humide sans hauteur",
                      "Chave et al. 2005, Oecologia 145:87-99"),
    "chave2005_dry_h": (chave2005_dry_h, ("D", "H", "rho"), "Chave 2005 forêt sèche avec hauteur",
                        "Chave et al. 2005, Oecologia 145:87-99"),
    "chave2005_moist_h": (chave2005_moist_h, ("D", "H", "rho"), "Chave 2005 forêt humide avec hauteur",
                          "Chave et al. 2005, Oecologia 145:87-99"),
    "chave2005_wet_h": (chave2005_wet_h, ("D", "H", "rho"), "Chave 2005 forêt très humide avec hauteur",
                        "Chave et al. 2005, Oecologia 145:87-99"),
}

EQUATION_KEYS = list(EQUATIONS.keys()) + ["custom"]


def _arr(x):
    return np.asarray(x, dtype="float64")


# ---------------------------------------------------------------- custom
_ALLOWED_FUNCS = {
    "exp": np.exp,
    "log": np.log,
    "ln": np.log,
    "log10": np.log10,
    "sqrt": np.sqrt,
    "pow": np.power,
    "abs": np.abs,
}
_ALLOWED_NAMES = {"D", "H", "rho", "E", "pi"}
_BINOPS = {
    ast.Add: np.add,
    ast.Sub: np.subtract,
    ast.Mult: np.multiply,
    ast.Div: np.divide,
    ast.Pow: np.power,
}


class EquationError(ValueError):
    pass


def validate_expression(expr):
    """Parse and check a custom allometric expression.

    Returns the set of variables used. Raises EquationError otherwise.
    """
    expr = (expr or "").replace("^", "**").strip()
    if not expr:
        raise EquationError("Équation vide.")
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise EquationError("Syntaxe invalide : {}".format(exc.msg))
    used = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Expression, ast.Load, ast.operator, ast.unaryop)):
            continue
        if isinstance(node, ast.BinOp):
            if type(node.op) not in _BINOPS:
                raise EquationError("Opérateur non autorisé.")
        elif isinstance(node, ast.UnaryOp):
            if not isinstance(node.op, (ast.USub, ast.UAdd)):
                raise EquationError("Opérateur unaire non autorisé.")
        elif isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in _ALLOWED_FUNCS:
                raise EquationError("Fonction non autorisée (permises : {}).".format(", ".join(sorted(_ALLOWED_FUNCS))))
            if node.keywords:
                raise EquationError("Arguments nommés non autorisés.")
        elif isinstance(node, ast.Name):
            if node.id in _ALLOWED_FUNCS:
                continue
            if node.id not in _ALLOWED_NAMES:
                raise EquationError("Variable inconnue : {} (permises : D, H, rho, E).".format(node.id))
            used.add(node.id)
        elif isinstance(node, ast.Constant):
            if not isinstance(node.value, (int, float)):
                raise EquationError("Seules les constantes numériques sont permises.")
        else:
            raise EquationError("Élément non autorisé : {}".format(type(node).__name__))
    return used


def evaluate_expression(expr, **variables):
    """Evaluate a validated custom expression on arrays."""
    validate_expression(expr)
    tree = ast.parse(expr.replace("^", "**").strip(), mode="eval")
    env = {k: _arr(v) for k, v in variables.items() if v is not None}
    env["pi"] = math.pi

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.BinOp):
            with np.errstate(all="ignore"):
                return _BINOPS[type(node.op)](ev(node.left), ev(node.right))
        if isinstance(node, ast.UnaryOp):
            v = ev(node.operand)
            return -v if isinstance(node.op, ast.USub) else v
        if isinstance(node, ast.Call):
            args = [ev(a) for a in node.args]
            with np.errstate(all="ignore"):
                return _ALLOWED_FUNCS[node.func.id](*args)
        if isinstance(node, ast.Name):
            if node.id not in env:
                raise EquationError("Variable {} non fournie.".format(node.id))
            return env[node.id]
        if isinstance(node, ast.Constant):
            return float(node.value)
        raise EquationError("Élément non autorisé.")

    return np.asarray(ev(tree), dtype="float64")


def tree_agb_kg(equation, D, H=None, rho=None, E=None, custom_expr=None):
    """AGB (kg) of trees with the selected equation.

    Missing heights with an equation that needs them raise an error;
    the caller decides whether to fall back on an H-D model.
    """
    if equation == "custom":
        out = evaluate_expression(custom_expr, D=D, H=H, rho=rho, E=E)
    else:
        if equation not in EQUATIONS:
            raise EquationError("Équation inconnue : {}".format(equation))
        func, needed, _label, _ref = EQUATIONS[equation]
        values = {"D": D, "H": H, "rho": rho, "E": E}
        for v in needed:
            if values[v] is None:
                raise EquationError("L'équation {} nécessite la variable {}.".format(equation, v))
        out = func(*[values[v] for v in needed])
    out = np.asarray(out, dtype="float64")
    out[~np.isfinite(out)] = np.nan
    return out


def fit_height_diameter(D, H):
    """Fit a log-log height-diameter model ln(H) = a + b ln(D).

    Returns (a, b, rse, n) where rse is the residual standard error in
    log space; predict with H = exp(a + b ln D + rse^2 / 2) (Baskerville
    bias correction).
    """
    D, H = _arr(D), _arr(H)
    ok = np.isfinite(D) & np.isfinite(H) & (D > 0) & (H > 0)
    if ok.sum() < 5:
        raise ValueError("Au moins 5 arbres avec D et H sont nécessaires pour ajuster le modèle H-D.")
    x, y = np.log(D[ok]), np.log(H[ok])
    b, a = np.polyfit(x, y, 1)
    res = y - (a + b * x)
    rse = float(np.sqrt(np.sum(res ** 2) / max(1, ok.sum() - 2)))
    return float(a), float(b), rse, int(ok.sum())


def predict_height(D, a, b, rse):
    return np.exp(a + b * np.log(_arr(D)) + rse ** 2 / 2.0)
