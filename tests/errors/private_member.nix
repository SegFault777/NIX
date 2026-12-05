-- expect-error: is private to module
use lib.secret
proc main() -> i32 is
    return secret.hidden()
end
