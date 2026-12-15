# NOVA Developer queue initializer

The queue is owned by the isolated runner supervisor (uid/gid 0:0) with mode
0700. POSIX ACLs grant only the NOVA API uid 10001 the access it needs to submit
jobs and read results. The runner child drops to uid/gid 65534 and does not
inherit the API's uid 10001 group, so it cannot list or read the queue volume.

The initializer requires a filesystem supporting POSIX ACLs. Docker named
volumes on supported Linux filesystems provide this. If ACL setup fails, the
container exits and the API dependency does not start; do not relax the queue
to world-readable permissions as a workaround.
