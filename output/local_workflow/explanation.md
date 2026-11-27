Both **lists** and **tuples** are ordered collections of elements. The main difference is **mutability**:

- **Lists are mutable**: their contents can be changed.
- **Tuples are immutable**: you can’t assign a new value to an individual tuple item.

```python
items = [1, 2, 3]       # list
point = (1, 2, 3)       # tuple

items[0] = 99           # lists are mutable
# point[0] = 99         # raises TypeError: tuples don't support item assignment
```

Tuples can still contain mutable objects, such as lists—the tuple’s item can’t be reassigned, but the contained list is itself mutable.

A common pattern is to use lists for collections you may change, and tuples for grouped values that stay fixed. Tuples often hold different kinds of values and are accessed by indexing or unpacking; list elements are often similar in type and accessed by iterating.