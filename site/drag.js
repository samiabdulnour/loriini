/* The picture rows that run off the right edge (.strip on Product, .drawn
   on the front) move by holding the left mouse button and dragging, as
   well as by the wheel, the trackpad, a finger or the keyboard. A drag
   does not count as a click on the picture under it. */
(function () {
  var rows = document.querySelectorAll('.strip, .drawn');
  Array.prototype.forEach.call(rows, function (row) {
    var from = 0, left = 0, held = false, moved = false;
    row.style.cursor = 'grab';
    row.addEventListener('dragstart', function (e) { e.preventDefault(); });   // no ghost of the picture
    row.addEventListener('mousedown', function (e) {
      if (e.button !== 0 || row.scrollWidth <= row.clientWidth) return;
      held = true; moved = false; from = e.clientX; left = row.scrollLeft;
    });
    window.addEventListener('mousemove', function (e) {
      if (!held) return;
      var dx = e.clientX - from;
      if (!moved && Math.abs(dx) < 5) return;
      if (!moved) { moved = true; row.style.scrollSnapType = 'none'; row.style.cursor = 'grabbing'; row.style.userSelect = 'none'; }
      row.scrollLeft = left - dx;
      e.preventDefault();
    });
    window.addEventListener('mouseup', function () {
      if (!held) return;
      held = false;
      if (moved) { row.style.scrollSnapType = ''; row.style.cursor = 'grab'; row.style.userSelect = ''; }
    });
    row.addEventListener('click', function (e) {
      if (moved) { e.preventDefault(); e.stopPropagation(); moved = false; }
    }, true);
  });
})();
