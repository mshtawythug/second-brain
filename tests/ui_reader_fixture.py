"""Shared synthetic Markdown for reader rendering and browser checks."""

SOURCE = r"""# Reader

## Alpha

- **Compass** — ~~Old~~ direction
  - Nested detail

| Object | Bearing |
| --- | --- |
| Needle | North[^一] |

- [x] Checked[^一]

> [!NOTE] Compass point
> Read **carefully**[^一].
>
> > [!TIP]
> > See [the index](tags/index.md) and [[Compass]].

## Alpha

$$
\frac{a_1+\sqrt{b}}{c^2} \le \pi
$$

$$\unknown{<unsafe>}$$

```text
[^一] [!WARNING] $$x$$
```

[^一]: A shared footnote.

    Second paragraph.
"""
