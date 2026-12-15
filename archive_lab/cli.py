"""Command-line grammar. Every outcome is one canonical JSON object on stdout; handled errors write
nothing to stderr."""
from . import canon, commands
from .errors import LabError
from .schema import HEX64, is_mid, is_tid

GRAMMAR = {
    "plan": ({"--source"}, set()),
    "archive": ({"--source", "--workspace"}, set()),
    "verify": ({"--bundle"}, {"--expected-id"}),
    "get": ({"--bundle"}, {"--message", "--thread", "--expected-id"}),
    "restore": ({"--bundle", "--workspace", "--target"}, {"--expected-id"}),
}


def parse(argv):
    """Return (command, {option: value}) or raise INPUT_SCHEMA."""
    if not argv or argv[0] not in GRAMMAR:
        raise LabError("INPUT_SCHEMA")
    command, rest = argv[0], argv[1:]
    required, optional = GRAMMAR[command]
    opts = {}
    if len(rest) % 2:
        raise LabError("INPUT_SCHEMA")
    for i in range(0, len(rest), 2):
        key, value = rest[i], rest[i + 1]
        if key not in required | optional or key in opts:
            raise LabError("INPUT_SCHEMA")
        opts[key] = value
    if not required <= set(opts):
        raise LabError("INPUT_SCHEMA")
    if command == "get" and len({"--message", "--thread"} & set(opts)) != 1:
        raise LabError("INPUT_SCHEMA")
    if "--message" in opts and not is_mid(opts["--message"]):
        raise LabError("INPUT_SCHEMA")
    if "--thread" in opts and not is_tid(opts["--thread"]):
        raise LabError("INPUT_SCHEMA")
    if "--expected-id" in opts and HEX64.fullmatch(opts["--expected-id"]) is None:
        raise LabError("INPUT_SCHEMA")
    return command, opts


def run(argv):
    """Return (exit status, stdout bytes)."""
    try:
        command, o = parse(argv)
        pin = o.get("--expected-id")
        try:
            if command == "plan":
                obj = commands.plan(o["--source"])
            elif command == "archive":
                obj = commands.archive(o["--source"], o["--workspace"])
            elif command == "verify":
                obj = commands.verify(o["--bundle"], pin)
            elif command == "get":
                obj = commands.get(o["--bundle"], o.get("--message"), o.get("--thread"), pin)
            else:
                obj = commands.restore(o["--bundle"], o["--workspace"], o["--target"], pin)
        except OSError:
            raise LabError("IO_ERROR") from None
    except LabError as err:
        return err.exit_status, canon.dumps(err.payload())
    return 0, canon.dumps(obj)
