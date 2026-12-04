"""Set a file-size limit in the native child without a threaded pre-exec hook."""

import os
import resource
import sys


if __name__ == "__main__":
    size = int(sys.argv[1])
    _, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(
        resource.RLIMIT_FSIZE,
        (size if hard == resource.RLIM_INFINITY else min(size, hard), hard),
    )
    os.execv(sys.argv[2], sys.argv[2:])
