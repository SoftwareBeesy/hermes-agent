/**
 * Release kill switch for the redesigned (Portal) desktop shell.
 *
 * Flip this single constant to `false` to ship a patch from `main` without the
 * redesign: both Electron main (window chrome, titlebar height, traffic lights)
 * and the renderer default to classic, ignore persisted opt-in values, and hide
 * the Settings toggle and its search entry from users.
 *
 * With the switch off, the shell is classic unconditionally: even `?shell=redesign`
 * and a stored opt-in are ignored, so no window can paint the redesign.
 */
export const PORTAL_SHELL_RELEASE_ENABLED: boolean = false
