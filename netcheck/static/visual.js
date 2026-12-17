// Progressive enhancements for the dashboard's scroll edges and mobile overlays.
(() => {
  const canMask = CSS.supports("mask-image", "linear-gradient(black, transparent)") ||
    CSS.supports("-webkit-mask-image", "linear-gradient(black, transparent)");

  if (canMask && "ResizeObserver" in window) {
    const watchEdges = (strip, vertical = false) => {
      if (!strip) return;
      const children = new Set();
      let queued = false;
      const update = () => {
        if (queued) return;
        queued = true;
        requestAnimationFrame(() => {
          queued = false;
          const extent = vertical ? strip.scrollHeight - strip.clientHeight : strip.scrollWidth - strip.clientWidth;
          // In RTL, current engines report negative scrollLeft from the inline start.
          const offset = vertical ? strip.scrollTop : Math.abs(strip.scrollLeft);
          strip.toggleAttribute("data-fade-start", extent > 1 && offset > 1);
          strip.toggleAttribute("data-fade-end", extent - offset > 1);
        });
      };
      const sizes = new ResizeObserver(update);
      sizes.observe(strip);
      const watchChildren = () => {
        for (const child of children) {
          if (child.parentElement === strip) continue;
          sizes.unobserve(child);
          children.delete(child);
        }
        for (const child of strip.children) {
          if (children.has(child)) continue;
          sizes.observe(child);
          children.add(child);
        }
        update();
      };
      new MutationObserver(watchChildren).observe(strip, {childList: true});
      strip.addEventListener("scroll", update, {passive: true});
      strip.dataset.scrollEdges = vertical ? "block" : "inline";
      watchChildren();
    };

    watchEdges(document.getElementById("grpTabs"));
    watchEdges(document.getElementById("modnav"));
    watchEdges(document.querySelector(".an-chips"));
    watchEdges(document.getElementById("navMoreSheet"), true);
  }

  const viewport = window.visualViewport;
  if (!viewport) return;
  const small = matchMedia("(max-width: 900px), (pointer: coarse)");
  const root = document.documentElement;
  let frame = 0;
  let lastHeight = 0;
  let lastInset = 0;
  const updateViewport = () => {
    if (frame) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      const input = document.activeElement;
      const editing = small.matches && Math.abs(viewport.scale - 1) < .01 &&
        input?.matches("input:is([type=text], [type=search], [type=password], [type=number], [type=email], [type=url], :not([type])), textarea, [contenteditable=true]");
      const height = editing ? Math.round(viewport.height) : 0;
      const inset = editing ? Math.max(0, Math.round(root.clientHeight - viewport.height - viewport.offsetTop)) : 0;
      if (height !== lastHeight) {
        if (height) root.style.setProperty("--visible-block", height + "px");
        else root.style.removeProperty("--visible-block");
        lastHeight = height;
      }
      if (inset !== lastInset) {
        if (inset) root.style.setProperty("--keyboard-inset", inset + "px");
        else root.style.removeProperty("--keyboard-inset");
        lastInset = inset;
      }
    });
  };
  viewport.addEventListener("resize", updateViewport, {passive: true});
  viewport.addEventListener("scroll", updateViewport, {passive: true});
  document.addEventListener("focusin", updateViewport);
  document.addEventListener("focusout", updateViewport);
})();
