// Drag a project card to another column or in front of another card (computers).
// Phones and keyboards use the "Move to..." button on each card, which needs no script.
(function () {
  var board = document.querySelector('[data-board]');
  if (!board) { return; }
  var dragged = null;
  board.addEventListener('dragstart', function (e) {
    var card = e.target.closest ? e.target.closest('[data-project]') : null;
    if (!card) { return; }
    dragged = card;
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', card.getAttribute('data-project'));
  });
  board.addEventListener('dragover', function (e) {
    if (dragged) { e.preventDefault(); }
  });
  board.addEventListener('drop', function (e) {
    if (!dragged) { return; }
    var column = e.target.closest('[data-stage]');
    if (!column) { return; }
    e.preventDefault();
    var before = e.target.closest('[data-project]');
    if (before === dragged) { dragged = null; return; }
    var form = document.createElement('form');
    form.method = 'post';
    form.action = '/projects/' + dragged.getAttribute('data-project') + '/move';
    var fields = {csrf_token: board.getAttribute('data-csrf'), stage: column.getAttribute('data-stage'),
                  before_id: before && before !== dragged ? before.getAttribute('data-project') : ''};
    Object.keys(fields).forEach(function (k) {
      var i = document.createElement('input');
      i.type = 'hidden'; i.name = k; i.value = fields[k];
      form.appendChild(i);
    });
    document.body.appendChild(form);
    form.submit();
  });
})();
