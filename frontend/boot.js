// Start Brython exactly once, after every resource has loaded.
// Replaces the inline onload="brython()" handler, which a strict CSP
// (no 'unsafe-inline' in script-src) would block.
//
// Brython 3.14.3 also auto-boots itself: on DOMContentLoaded (a WINDOW-level
// listener), when document.body.onload is unset — it is, since the inline
// handler was removed for the CSP — it sets body.onload = brython().  Its
// internal brython_called flag only guards observer setup; run_scripts()
// executes on EVERY call.  So the auto-boot plus our load listener below ran
// app.py twice: two App() instances, every event handler bound twice, and
// two login emails per click.  Brython's listener is registered before this
// file loads, so it runs first; we clear the body.onload hook it installed
// and keep the single explicit boot below.
window.addEventListener('DOMContentLoaded', function () {
    if (document.body) {
        document.body.onload = null;
    }
});

window.addEventListener('load', function () {
    brython();
});
