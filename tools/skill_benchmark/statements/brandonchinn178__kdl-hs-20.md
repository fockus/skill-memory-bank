How to preserve position information after parsing?
Hi @brandonchinn178! I wish to use KDL for a tool that would read and validate user-provided configuration files.


Down the validation pipeline, I want to be able to raise data validation errors from otherwise well-formed documents, and point the end-user to the position where the invalid data is.

I'm not quite sure where to begin, though.

### Additional contract requirements

# Opt-in source locations for parsed KDL

The parser supports an opt-in mode that records the source range of every
parsed syntax-tree element. This allows validation performed after parsing to
report the location of the offending document element.

## Parsing API

The public configurable entry points are:

```haskell
KDL.parseWith     :: KDL.ParseConfig -> Text -> Either Text KDL.Document
KDL.parseFileWith :: KDL.ParseConfig -> FilePath -> IO (Either Text KDL.Document)
```

`KDL.ParseConfig` is an exported record with these fields:

```haskell
KDL.filepath     :: FilePath
KDL.includeSpans :: Bool
```

It has a `Default` instance. `KDL.def :: KDL.ParseConfig` has an empty
`filepath` and `includeSpans = False`; callers request locations with, for
example, `KDL.def { KDL.includeSpans = True }`. `parseFileWith` uses the path
passed to it as the parser's `filepath`, so parse errors identify that file.

The existing `KDL.parse` and `KDL.parseFile` entry points remain available and
are equivalent to parsing with locations disabled. Parsing done by the
existing decoder entry points (`KDL.decodeWith` and `KDL.decodeFileWith`) also
continues to use this location-disabled behavior.

## Location data in the AST

`KDL.Document` remains an alias for `KDL.NodeList`. Each AST element stores
formatting and location metadata in an exported `ext` record. The exported
extension types are:

- `KDL.NodeListExtension`
- `KDL.NodeExtension`
- `KDL.EntryExtension`
- `KDL.ValueExtension`
- `KDL.AnnExtension`
- `KDL.IdentifierExtension`

Each extension record has a `format :: Maybe ...Format` field and a
`span :: KDL.Span` field. Thus source locations are available for documents
and nested node lists, nodes, entries, values, type annotations, and
identifiers. With `OverloadedRecordDot`, for example, a node's range is read as
`node.ext.span` and its name's range as `node.name.ext.span`; callers may also
pattern-match the exported records.

`KDL.Span` is an exported record:

```haskell
data Span = Span
  { startLine :: Int
  , startCol  :: Int
  , endLine   :: Int
  , endCol    :: Int
  }
```

It has `Show`, `Eq`, `Ord`, and `Default` instances.

## Span semantics

A non-default span is an inclusive source range:

- Lines and columns are 1-based.
- Columns count decoded characters, not UTF-8 bytes.
- Leading whitespace and comments before an element are not part of that
  element's span.
- An identifier covers its complete identifier token. A type annotation covers
  its surrounding parentheses, while the annotation's identifier has its own
  inner span.
- A value covers its optional type annotation through the end of its value
  token. A positional entry has the same range as its value; a property entry
  covers its key through its value.
- A node covers its optional type annotation or name through its final entry or
  children block and includes an explicit node terminator. When the terminator
  is a line break, the inclusive end coordinate is the last source character
  before that line break.
- A nested node list covers its contained nodes, excluding the surrounding
  braces and indentation before its first node. A document span covers its
  parsed node sequence using the same node-list rules.

When `includeSpans` is `False`, every element instead carries
`KDL.def :: KDL.Span`, whose four coordinates are all zero. Apart from the
extension metadata, enabling spans does not change the parsed tree.

## Constructed values and formatting compatibility

The former per-element `format` metadata is preserved as the `format` member
of the corresponding extension record. Every extension type has a `Default`
instance with `format = Nothing` and `span = KDL.def`, so callers constructing
AST values can use `ext = KDL.def`. `KDL.toIdentifier` likewise creates an
identifier with default formatting and a zero span. Rendering and decoding
continue to use the formatting member of `ext`; recording spans does not alter
the rendered KDL or decoded values.
