"""The installed app's core (PyInstaller's entry): `subtle-core --core` is what the
shell runs, `subtle-core mcp` is the MCP server Claude starts; anything else is
`python -m subtle`'s command line."""

import sys

if sys.argv[1:2] == ["mcp"]:
    del sys.argv[1]
    from subtle.mcp import main
else:
    from subtle.__main__ import main

sys.exit(main())
