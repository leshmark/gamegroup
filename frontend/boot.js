// Start Brython once every resource has loaded.
// Replaces the inline onload="brython()" handler, which a strict CSP
// (no 'unsafe-inline' in script-src) would block.
window.addEventListener('load', function () {
    brython();
});
