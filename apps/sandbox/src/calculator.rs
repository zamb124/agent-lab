//! Numeric expression language for the calculator tool. The tree is never executed.
use anyhow::{Context, Result, bail, ensure};
use std::f64::consts::{E, PI, TAU};
use tree_sitter::Node;

#[derive(Copy, Clone)]
enum Number {
    Int(i128),
    Real(f64),
}
impl Number {
    fn real(self) -> f64 {
        match self {
            Self::Int(i) => i as f64,
            Self::Real(f) => f,
        }
    }
    fn finite(n: f64) -> Result<Self> {
        ensure!(n.is_finite(), "math domain or range error");
        Ok(Self::Real(n))
    }
    fn integer(n: f64) -> Result<Self> {
        ensure!(
            n.is_finite() && n.abs() < (i128::MAX as f64),
            "integer out of range"
        );
        Ok(Self::Int(n as i128))
    }
    fn binary(self, operator: &str, other: Self) -> Result<Self> {
        use Number::*;
        if let (Int(a), Int(b)) = (self, other) {
            let exact = match operator {
                "+" => a.checked_add(b),
                "-" => a.checked_sub(b),
                "*" => a.checked_mul(b),
                "**" if b >= 0 => a.checked_pow(b.try_into()?),
                "//" | "%" => {
                    let r = a.checked_rem(b).context("division by zero or overflow")?;
                    let adjust = r != 0 && (a < 0) != (b < 0);
                    if operator == "%" {
                        Some(if adjust { r + b } else { r })
                    } else {
                        Some(a / b - i128::from(adjust))
                    }
                }
                "/" | "**" => return Real(self.real()).binary(operator, other),
                _ => bail!("unsupported operator"),
            };
            return Ok(Int(exact.context("integer out of range")?));
        }
        let (a, b) = (self.real(), other.real());
        Self::finite(match operator {
            "+" => a + b,
            "-" => a - b,
            "*" => a * b,
            "/" => a / b,
            "**" => a.powf(b),
            "//" => (a / b).floor(),
            "%" => {
                let r = a % b;
                if r != 0.0 && r.is_sign_negative() != b.is_sign_negative() {
                    r + b
                } else {
                    r
                }
            }
            _ => bail!("unsupported operator"),
        })
    }
}
fn function(name: &str, values: &[Number]) -> Result<Number> {
    let x = values.first().context("missing argument")?.real();
    if matches!(name, "min" | "max") {
        return Ok(values
            .iter()
            .copied()
            .reduce(|a, b| {
                if (name == "min" && a.real() > b.real()) || (name == "max" && a.real() < b.real())
                {
                    b
                } else {
                    a
                }
            })
            .unwrap());
    }
    if let [_, y] = values {
        return Number::finite(match name {
            "pow" => x.powf(y.real()),
            "log" => x.log(y.real()),
            _ => bail!("invalid arity"),
        });
    }
    ensure!(values.len() == 1, "invalid arity");
    Number::finite(match name {
        "sin" => x.sin(),
        "cos" => x.cos(),
        "tan" => x.tan(),
        "asin" => x.asin(),
        "acos" => x.acos(),
        "atan" => x.atan(),
        "sqrt" => x.sqrt(),
        "exp" => x.exp(),
        "log" => x.ln(),
        "log10" => x.log10(),
        "log2" => x.log2(),
        "abs" => match values[0] {
            Number::Int(i) => return Ok(Number::Int(i.checked_abs().context("integer overflow")?)),
            _ => x.abs(),
        },
        "ceil" => return Number::integer(x.ceil()),
        "floor" => return Number::integer(x.floor()),
        "round" => return Number::integer(x.round_ties_even()),
        _ => bail!("unsupported function"),
    })
}
fn evaluate(node: Node<'_>, s: &str, depth: usize) -> Result<Number> {
    ensure!(depth <= 64, "expression too deep");
    let text = &s[node.byte_range()];
    let sub = |n: Node<'_>| evaluate(n, s, depth + 1);
    let child = |name: &str| node.child_by_field_name(name).context("missing operand");
    match node.kind() {
        "module" | "expression_statement" | "parenthesized_expression" => {
            ensure!(node.named_child_count() == 1, "expected one expression");
            sub(node.named_child(0).context("missing expression")?)
        }
        "integer" => Ok(Number::Int(text.replace('_', "").parse()?)),
        "float" => Number::finite(text.replace('_', "").parse()?),
        "identifier" => Number::finite(match text {
            "pi" => PI,
            "e" => E,
            "tau" => TAU,
            _ => bail!("unknown identifier"),
        }),
        "unary_operator" => Number::Int(0).binary(
            &s[child("operator")?.byte_range()],
            sub(child("argument")?)?,
        ),
        "binary_operator" => {
            sub(child("left")?)?.binary(&s[child("operator")?.byte_range()], sub(child("right")?)?)
        }
        "call" => {
            let function_name = child("function")?;
            ensure!(
                function_name.kind() == "identifier",
                "expected a function name"
            );
            let args = child("arguments")?;
            let mut cursor = args.walk();
            let values = args
                .named_children(&mut cursor)
                .map(sub)
                .collect::<Result<Vec<_>>>()?;
            function(&s[function_name.byte_range()], &values)
        }
        _ => bail!("unsupported expression"),
    }
}
pub(crate) fn calculate(source: &str) -> Result<String> {
    let source = source.trim();
    ensure!(
        !source.is_empty() && source.len() <= 4096,
        "invalid expression length"
    );
    let tree = crate::syntax::parse("python", source)?;
    let value = match evaluate(tree.root_node(), source, 0)? {
        Number::Int(n) => n.to_string(),
        Number::Real(n) => format!("{n:?}"),
    };
    Ok(format!("Результат: {value}"))
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn precedence_and_numeric_domains() {
        for (s, value) in [
            ("2+3*4", "14"),
            ("-2**2", "-4"),
            ("-7//3", "-3"),
            ("7%-3", "-2"),
            ("sqrt(4)", "2.0"),
            ("round(2.5)", "2"),
            ("min(2,4)", "2"),
        ] {
            assert_eq!(calculate(s).unwrap(), format!("Результат: {value}"));
        }
        for s in [
            "1/0", "sqrt(-1)", "x()", "a.b()", "2;3", "True", "~2", "2**99999", "pi+inf",
        ] {
            assert!(calculate(s).is_err());
        }
    }
}
