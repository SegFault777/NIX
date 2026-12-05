-- expect-error: must be unique
use lib.x.util
use lib.y.util
proc main() -> i32 is
    return 0
end
