# Python

Read `general.md` first.

## Structure

- **A class owns the state of a tool.** Build a tool as a class that holds
  its state on the instance.
  - Use instance methods. Do not use `@staticmethod`. Use a module-level
    function only for a pure helper that another module also imports.
  - `__init__` takes the tool's Params as
    `params: XyzParams | None = None`. If `params` is `None`, it builds
    `XyzParams()`. It parses nothing and asks nothing, so a test can build
    the object directly.
  - A test class that runs as a script follows the same rule. pytest does
    not collect a class that has an `__init__`, so a pytest test gets its
    Params from a fixture.
- **`main()` owns the command line.** It builds the parser, parses the
  arguments, and runs any interactive prompts. Then it builds the Params,
  constructs the object, and calls one method. The
  `if __name__ == "__main__":` block calls `main()` and nothing else.
  - Use `argparse`. Every flag has `help` text.
  - Build the parser with `argument_default=argparse.SUPPRESS`. A flag that
    the user leaves out is then absent from `vars(args)`, and the field
    default applies. Do not repeat the default in the flag.
  - Build the Params with `XyzParams.model_validate(vars(args))`. If it
    raises `ValidationError`, call `parser.error(str(error))`, which exits
    with code 2.
- **Params are pydantic models.** Each tool has one `BaseModel` that holds
  all of its inputs, named after the tool: `FlashParams` for `Flash`.
  - Every field has `Field(description=...)`.
  - Give a field a default when a sensible one exists. Otherwise the field
    stays required. Then `XyzParams()` raises a `ValidationError`, so a
    test of that class passes its Params in.
  - Set `model_config = ConfigDict(extra="forbid")`. Then an unknown key,
    such as a flag with a wrong `dest`, raises an error and is not ignored.
  - If the project does not use pydantic yet, ask before you add it.
- **A Params takes a flat dict from `main()`.** The keys are the field
  names: `{"image": "a.bin"}`.

  A tool needs only its Params class, its tool class, and `main()`:

  ```python
  class FlashParams(BaseModel):
      model_config = ConfigDict(extra="forbid")
      image: Path = Field(description="Firmware image to flash.")


  class Flash:
      def __init__(self, params: FlashParams | None = None) -> None:
          self.params = params if params is not None else FlashParams()

      def run(self) -> None: ...


  def main() -> None:
      parser = argparse.ArgumentParser(argument_default=argparse.SUPPRESS)
      parser.add_argument("-i", "--image", required=True,
                          help="Firmware image to flash.")
      args = parser.parse_args()
      try:
          params = FlashParams.model_validate(vars(args))
      except ValidationError as error:
          parser.error(str(error))
      Flash(params).run()


  if __name__ == "__main__":
      main()
  ```

- **Compose Params. Do not inherit them.** A group of fields that several
  tools share is its own Params class, held as a field of each tool's
  Params. Do not subclass a Params to add fields. Only a Params with a
  nested field needs these additions:
  - A flag for a nested field has a dotted `dest`, so its key in the flat
    dict has a dot in it: `{"image": "a.bin", "target.host": "b2"}`.
  - The Params has a `mode="before"` model validator. It turns the dotted
    keys into nested dicts with `nest()`, a helper in one shared module of
    the project.
  - Code that builds a Params directly passes the nested Params objects,
    not dotted keys.

  The example adds a shared `TargetParams` to the tool above:

  ```python
  def nest(flat: dict[str, Any]) -> dict[str, Any]:
      """Turn {"target.host": "b2"} into {"target": {"host": "b2"}}."""
      nested: dict[str, Any] = {}
      for key, value in flat.items():
          *parents, name = key.split(".")
          node = nested
          for parent in parents:
              node = node.setdefault(parent, {})
          node[name] = value
      return nested


  class TargetParams(BaseModel):
      model_config = ConfigDict(extra="forbid")
      host: str = Field("localhost", description="Host name of the board.")
      port: int = Field(22, gt=0, le=65535, description="SSH port.")


  class FlashParams(BaseModel):
      model_config = ConfigDict(extra="forbid")
      image: Path = Field(description="Firmware image to flash.")
      target: TargetParams = Field(default_factory=TargetParams,
                                   description="Board to flash.")

      @model_validator(mode="before")
      @classmethod
      def _nest_dotted_keys(cls, data: Any) -> Any:
          return nest(data) if isinstance(data, dict) else data


  def main() -> None:
      parser = argparse.ArgumentParser(argument_default=argparse.SUPPRESS)
      parser.add_argument("-i", "--image", required=True,
                          help="Firmware image to flash.")
      parser.add_argument("--target-host", dest="target.host",
                          help="Host name of the board.")
      parser.add_argument("--target-port", dest="target.port",
                          help="SSH port of the board.")
      args = parser.parse_args()
      try:
          params = FlashParams.model_validate(vars(args))
      except ValidationError as error:
          parser.error(str(error))
      Flash(params).run()
  ```

- **Call other Python code in-process.** Import the other script as a module
  and call its functions. Do not run it with `subprocess`. Use `subprocess`
  only for programs that are not Python, or when you need process isolation.
- **Validate in the Params model, not only in argparse.** A Python caller
  gets the same checks as the command line. Put choices, ranges, and
  minimum lengths on the field.
- **Read each value from the Params.** Do not read one input source, such
  as `sys.argv`, to choose a class or a path.
- **A shared Params class holds only the fields that each of its users has.**
- **A function takes only the Params classes that it reads,** not the whole
  Params. The `__init__` of a tool still takes the tool's Params.
- **Pass a resolved value to the code that needs it.** Do not leave it only
  on the caller.
- **Copy a model with `model_copy(update=...)`.** Do not validate it again,
  because validation can coerce a value.
- **Call with keyword arguments** when two adjacent parameters have the
  same type.
- **Type hints** on every public function and method signature.
- **`pathlib.Path`** for paths, not string concatenation.

## Errors

- **No bare `except:`**, and no `except Exception: pass`. Catch the exception
  you expect, and let the others propagate.
- **Context managers** (`with`) for files, locks, sockets, and devices.
- **Library code raises. Only `main()` exits.** `main()` prints the reason
  and exits with a non-zero code. A function that raises a usage error puts
  the message in the exception.
- **Assign state on an object only after every validation rule passes.**
- **Write each attribute that a reader expects,** also when its value equals
  the default.
- **A helper does not change hidden global state.** If a library call must
  change it, the caller saves and restores it.
- **Check the return code of each child process.**

## Output

- **Print what the user needs, not what the code parsed.** Do not print
  intermediate data such as raw records or decoded tables unless the user
  asks for it, or a `--verbose` flag requests it.
- **Use the project's print helpers.** If the project provides coloured
  output helpers, reserve green for success and red for failure. Use a
  distinct, neutral colour for step headers and banners. A step header is
  not a success.
- **`logging`** for library code. `print` only in the tool's top-level output
  path.

## Comments and docstrings

- **Docstrings** in the format the project already uses (Google style if
  there is none). The limits in `general.md` apply: summary at most 5 lines,
  an `Args:` entry only when the name and the type hint
  do not explain the parameter, at most 2 lines.
- **A run of consecutive `#` lines is a block comment.** At most 10 lines
  before a function or class, and at most 5 lines inside a function body.
- **Docstrings describe behaviour**, not attribute names or the helper calls
  the method makes.

## Style

- **f-strings** for formatting. `%` formatting only in `logging` calls,
  where the arguments stay lazy.
- **A name that only its own module uses starts with `_`.** This applies to
  a method and to a module-level name.
- **Run the project's formatter and linter** (for example, `ruff` or `black`)
  at commit time, not before every run.
