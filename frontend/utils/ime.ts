import type React from "react";

// A key that belongs to an IME composition, such as the Enter that confirms it.
// Safari reports that Enter with keyCode 229 and isComposing already false.
export function isImeKey(e: React.KeyboardEvent): boolean {
    return e.nativeEvent.isComposing || e.keyCode === 229;
}
