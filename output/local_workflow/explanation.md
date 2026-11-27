Both **lists** and **tuples** are ordered collections of elements. The key difference is whether the collection can be changed:

- **List:** mutable, so its elements can be changed.
- **Tuple:** immutable, so you can’t assign a new value to one of its individual items.

For example, `[1, 2, 3]` is a list, while `(1, 2, 3)` is a tuple. Tuples can also contain mutable objects, such as lists, even though the tuple’s own items can’t be reassigned.