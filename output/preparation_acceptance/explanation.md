## Lists vs. tuples

Both are Python sequence types: they hold items in order, and you can access items by index.

- **Lists are mutable** — you can change their contents after creating them.
- **Tuples are immutable** — you can’t assign to or replace their individual items.

```python
colors = ["red", "blue"]   # list
colors[0] = "green"        # allowed

point = (3, 5)             # tuple
# point[0] = 4             # TypeError
```

Use a **list** when you expect the collection to change. Use a **tuple** when the items should stay fixed. Tuples are often used for related values of different kinds; lists are often used for collections of similar items.

A one-item tuple needs a trailing comma:

```python
one_item = ("hello",)
```

A tuple can contain a mutable object, such as a list. The tuple itself remains immutable, but that inner list can still change.
