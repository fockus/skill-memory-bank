Rework the relationships API
There is a bit of redundancy in how relations work. When e.g. you do

```julia
new_entity!(world, (Position(), ChildOf()); relations=(ChildOf => parent,))
```

You repeat the relation type two times.

I think we can actually be able to make this work:

```julia
new_entity!(world, (Position(), ChildOf() => parent))
```

and it should be the same for the rest of the API.

[HIDDEN]
