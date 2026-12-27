// Runs before the page is drawn, so a dark screen never flashes white.
try { const t = localStorage.getItem('theme'); if (t) document.documentElement.dataset.theme = t; } catch (e) {}
