Feature request: support locale option
Could you add support for specifiying the locale via methods such as DOTNET_CLI_UI_LANGUAGE environment variable, so users can force the language of the output?
The server currently prints output in Neovim in the system locale. 
Motivation:
* Consistent logs/diagnostics across different OS locales
* Easier searching/copy/paste of errors in issues/docs/team chats
* Aligns with common practice of forcing English output in tooling

Workaround:
Go to `0.22.0\csharp-ls\0.22.0\tools\net10.0\any` and remove the subdirectory named in the language code

### Additional contract requirements

Locale selection

The server must allow users to force the locale used for its user-visible
output (log messages and reported diagnostics), independent of the operating
system's default locale. A locale value is a .NET culture name, for example
`en-US` or `de`, as accepted by the .NET culture APIs.

Locale selection must be supported through each of the following interfaces:

- The `DOTNET_CLI_UI_LANGUAGE` environment variable. When it is set to a
  valid culture name, the server must use that culture for its user-visible
  output unless overridden as described below.
- A `--locale <culture>` command-line option. When it is supplied, it must
  take priority over the `DOTNET_CLI_UI_LANGUAGE` environment variable.
- A `csharp.locale` workspace configuration value, delivered at runtime via
  the `workspace/didChangeConfiguration` notification. When the
  configuration value changes, the newly selected locale must apply to
  output produced afterwards; in particular, diagnostics reported after the
  update must be emitted in the newly selected language.

When no locale is configured through any of these mechanisms, the server
continues to use the operating system's default locale.
