FAIL_LIMIT = 5


def overall_result(fails, completed, error=False):
    if fails > FAIL_LIMIT:
        return "FAIL"
    if error:
        return "ERROR"
    if completed:
        return "PASS"
    return "TESTING"
