(() => {
  const start = document.querySelector('#install');
  const { tarball } = start.dataset;
  // Local preview only. Keep command text independent of paths and queries.
  if (!/^http:\/\/(localhost|127\.0\.0\.1):\d+$/.test(location.origin) ||
      !/^bw-[a-f0-9]{12}\.tgz$/.test(tarball)) return;

  const tabs = [...start.querySelectorAll('[role=tab]')];
  const panel = start.querySelector('[role=tabpanel]');
  const status = document.querySelector('#copy-status');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const url = location.origin + '/' + tarball;
  const modes = [
    ['Set up Bloodwork from ', location.origin + '/setup.txt', ' and read its skill.'],
    ['npm i -g ', url, '']
  ];
  const button = start.querySelector('.snippet');
  const text = button.querySelector('.snippet-text');
  let active = -1;

  function reset(control) {
    clearTimeout(control.timer);
    control.classList.remove('copied','manual');
    control.attempt = (control.attempt || 0) + 1;
  }
  function select(index) {
    if (index === active) return;
    const moved = active >= 0;
    active = index;
    reset(button);
    status.textContent = '';
    start.classList.toggle('terminal', index === 1);
    tabs.forEach((tab,i) => {
      tab.setAttribute('aria-selected', String(i===index));
      tab.tabIndex = i===index ? 0 : -1;
    });
    panel.setAttribute('aria-labelledby',tabs[index].id);
    button.setAttribute('aria-label',index ? 'Copy npm install command' : 'Copy agent setup prompt');
    const [before, address, after] = modes[index];
    const accent = document.createElement('span');
    accent.textContent = address;
    text.replaceChildren(before, accent, after);
    if (moved && !reduced.matches) {
      text.getAnimations().forEach(animation => animation.cancel());
      text.animate([
        {opacity:0}, {opacity:1}
      ], {duration:180,easing:'ease-out'});
    }
  }

  function makeCopyable(control) {
    const content = control.querySelector('.snippet-text');
    control.addEventListener('click',async () => {
      reset(control);
      const attempt = control.attempt;
      try {
        await navigator.clipboard.writeText(content.textContent);
      } catch {
        if (attempt !== control.attempt) return;
        // Make the text selectable even when permission is unavailable.
        const range = document.createRange();
        range.selectNodeContents(content);
        const selected = getSelection();
        selected.removeAllRanges();
        selected.addRange(range);
        status.textContent = 'Text selected. Press Command C to copy.';
        control.classList.add('manual');
        return;
      }
      if (attempt !== control.attempt) return;
      control.classList.remove('manual');
      control.classList.add('copied');
      status.textContent = 'Copied to clipboard';
      control.timer = setTimeout(() => {reset(control); status.textContent='';},1800);
    });
  }
  tabs.forEach((tab,i) => {
    tab.addEventListener('click',() => select(i));
    tab.addEventListener('keydown',event => {
      const index = {ArrowLeft:1-i,ArrowRight:1-i,Home:0,End:1}[event.key];
      if (index === undefined) return;
      event.preventDefault();
      select(index);
      tabs[index].focus();
    });
  });

  for (const other of document.querySelectorAll('[data-alternate]')) {
    other.querySelector('.snippet-text').textContent = 'npm i -g --prefix "$HOME/.bloodwork-cli" ' + url;
    other.append(button.querySelector('.copy').cloneNode(true));
  }
  for (const control of document.querySelectorAll('.snippet')) makeCopyable(control);
  select(0);
  start.hidden=false;
})();
