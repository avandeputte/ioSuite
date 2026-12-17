/** A library of one's own beside the family's: the Family / Mine switch, giving one's photos to the family, the offers
 *  of those who may not change the family's library themselves, and (admins) where each person's library is. */
import { $, LIB, TOAST_LONG, act, api, del, errorBox, fill, fmtBytes, fmtWhen, h, icon, loadingBox, main, nf, plural, post, setLibrary } from './core.js';
import { S, onRoute, pollSoon, toast, toastError } from './state.js';
import { clearSelection, confirmDialog, modal } from './actions.js';
import { pageTitle } from './pages.js';
import { dropPhotos } from './grid.js';
import { LB, closeLightbox, details } from './lightbox.js';

/** The switch in the top bar, for anyone signed in: every page shows the one library it says. */
export function drawLibrarySwitch() {
  document.body.classList.toggle('mine', LIB.mine);
  const el = $('#libswitch'); if (!el) return;
  el.hidden = !S.OWN_LIBRARY;
  if (el.hidden || el.dataset.shows === String(LIB.mine)) return;
  el.dataset.shows = String(LIB.mine);
  const side = (mine, label, ic, title) => h('button', { type: 'button', class: LIB.mine === mine ? 'on' : '', 'aria-pressed': String(LIB.mine === mine), title, onclick: () => showLibrary(mine) }, icon(ic), h('span', null, label));
  fill(el, h('div', { class: 'seg libseg', role: 'group', 'aria-label': 'Library' },
    side(false, 'Family', 'group', 'The family’s library'), side(true, 'Mine', 'person', 'Your own library: only you see what is in it')));
}
/** Show the other library. The page loads again from its first page: nothing drawn or remembered for one library
 *  (the photos, the tags, a selection, an open dialog) stays on screen for the other. */
export function showLibrary(mine) {
  if (LIB.mine === !!mine) return;
  setLibrary(mine);
  history.replaceState(null, '', '#/explore');
  location.reload();
}
/** The Offers link of the sidebar: there while offers wait for this person's answer (the family's library, its
 *  editors) or while this person has offers of their own listed (their library), with how many. */
export function drawOffersLink() {
  const a = $('#nav a[data-v="offers"]'); if (!a) return;
  a.hidden = !S.OFFERS;
  const n = a.querySelector('.nb'); if (n) n.textContent = S.OFFERS ? nf.format(S.OFFERS) : '';
}

/** Beside a tag or a person that is one's own (in one's own library, among the family's): nobody else sees it. */
export const ownMark = () => h('span', { class: 'ownmark', title: 'Only yours: nobody else sees this one' }, icon('lock'));

/** A library of one's own that holds nothing yet: what it is, and how photos get into it. */
export const emptyMine = () => h('div', { class: 'empty' },
  h('div', null, 'Your own library is empty.'),
  h('div', { class: 'muted emptysub' }, 'Photos you add here are yours alone: nobody else in the family sees them. You can give or offer any of them to the family’s library later.'),
  h('div', { class: 'mt6' }, h('a', { class: 'pillbtn on', href: '#/import' }, icon('add'), 'Add photos')));

// ---- one's own photos for the family
/** Copy or move these photos of one's own library to the family's: at once for those who may change the family's
 *  library, as an offer a parent answers for everyone else. */
export function giveDialog(ids) {
  const direct = S.FAMILY_EDITING, n = ids.length;
  const said = (r, mode) => {
    if (r.offered) return `${plural(r.offered.length, 'photo')} offered to the family. A parent decides; Offers shows the answer.`;
    const bits = [`${plural(r.given.length, 'photo')} ${mode === 'move' ? 'moved' : 'copied'} to the family’s library`];
    if (r.skipped.length) bits.push(`${nf.format(r.skipped.length)} already there`);
    if (r.failed.length) bits.push(`${nf.format(r.failed.length)} not (${r.failed[0].error})`);
    return bits.join(', ') + '.';
  };
  const give = (mode) => async () => {
    back.remove();
    const r = await act(() => post('api/family/give', { ids, mode }), { toast: (x) => said(x, mode), ms: TOAST_LONG });
    if (!r) return;
    clearSelection();
    if (r.trashed?.length) {  // moved: they left this library, like photos put in the trash
      r.trashed.forEach((i) => details.delete(i));
      if (LB.open) closeLightbox();
      if (S.route.view === 'photos') dropPhotos(r.trashed); else { S.viewKey = null; onRoute(); }
    }
    pollSoon(600);
  };
  const back = modal(`${direct ? 'Give' : 'Offer'} ${n === 1 ? 'this photo' : plural(n, 'photo')} to the family`,
    h('p', null, direct
      ? 'The family’s library gets each photo with its date, place, title and caption, and the family’s tags and people. Tags and people of your own stay with you.'
      : 'A parent sees the photos you offer and decides whether the family’s library takes them. Until then, and if the answer is no, they stay yours alone.'),
    h('p', { class: 'muted' }, 'Copy keeps the photo in your library too. Move puts yours in your trash once the family has it.'),
    { buttons: ['Cancel', ['Move', give('move')], ['Copy', give('copy'), 'on']] });
}

// ---- the offers
const MODE = { copy: 'a copy', move: 'the photo itself (moved)' };
/** #/offers. In the family's library, for its editors: the photos people offer, to accept or decline. In one's own:
 *  what one offered and what became of it. */
export function showOffers() { return LIB.mine ? myOffers() : familyOffers(); }

async function familyOffers() {
  const body = h('div', null, loadingBox());
  main.replaceChildren(h('div', { class: 'page' }, pageTitle('group', 'indigo', 'Offered photos'),
    h('p', { class: 'muted intro mt0' }, 'Photos people offer the family from their own libraries. Accept takes a photo into the family’s library; Decline leaves it with its owner, who sees the answer. While an offer waits, only its owner and the people who answer it see the photo.'), body));
  let d; try { d = await api('api/offers'); } catch (e) { fill(body, errorBox(e)); return; }
  if (S.route.view !== 'offers') return;
  if (!d.offers.length) { fill(body, h('div', { class: 'empty' }, 'No photo is waiting for an answer.')); return; }
  const answer = async (o, yes) => {
    let r; try { r = await post(`api/offers/${o.id}/${yes ? 'accept' : 'decline'}`, {}); } catch (e) { toastError(e); return false; }
    if (r.state === 'pending') { toast(`${o.name} could not be taken: ${r.failed?.[0]?.error || 'try again'}.`); return false; }
    return true;
  };
  const done = (what) => { toast(what); pollSoon(300); familyOffers(); };
  const one = async (o, yes) => { if (await answer(o, yes)) done(yes ? `${o.name} is in the family’s library.` : `${o.name} declined.`); };
  const all = async (yes) => {
    if (!await confirmDialog(yes ? `Take all ${plural(d.offers.length, 'photo')} into the family’s library?` : `Decline all ${plural(d.offers.length, 'photo')}? They stay with their owners.`, { ok: yes ? 'Accept all' : 'Decline all', danger: !yes })) return;
    let n = 0; for (const o of d.offers) if (await answer(o, yes)) n++;
    done(`${plural(n, 'photo')} ${yes ? 'accepted' : 'declined'}.`);
  };
  const look = (o) => modal(o.name, h('img', { class: 'offerbig', src: `api/offers/${o.id}/image?size=p`, alt: o.name }),
    h('p', { class: 'muted' }, `Offered by ${o.ownerName || 'someone'} on ${fmtWhen(o.at)}, as ${MODE[o.mode]}.`),
    { buttons: ['Close'] });
  fill(body,
    d.offers.length > 1 ? h('div', { class: 'toolbar my10' }, h('span', { class: 'muted' }, `${plural(d.offers.length, 'photo')} waiting`),
      h('button', { class: 'pillbtn', onclick: () => all(true) }, 'Accept all'), h('button', { class: 'pillbtn', onclick: () => all(false) }, 'Decline all')) : null,
    h('div', { class: 'cards offers' }, d.offers.map((o) => h('div', { class: 'card' },
      h('span', { class: 'cv', role: 'button', tabindex: 0, title: 'Look at it larger', onclick: () => look(o), onkeydown: (e) => { if (e.key === 'Enter') look(o); } },
        h('img', { src: `api/offers/${o.id}/image`, alt: o.name, loading: 'lazy' })),
      h('div', { class: 'nm' }, o.name),
      h('div', { class: 'sb' }, `${o.ownerName || 'Someone'} offers ${o.mode === 'move' ? 'the photo itself' : 'a copy'}`),
      h('div', { class: 'sb' }, fmtWhen(o.at)),
      h('div', { class: 'btnrow' }, h('button', { class: 'pillbtn small on', onclick: () => one(o, true) }, 'Accept'), h('button', { class: 'pillbtn small', onclick: () => one(o, false) }, 'Decline'))))));
}

async function myOffers() {
  const body = h('div', null, loadingBox());
  main.replaceChildren(h('div', { class: 'page' }, pageTitle('group', 'indigo', 'Offered to the family'),
    h('p', { class: 'muted intro mt0' }, 'The photos you offered the family’s library, and what a parent answered. An offer that still waits can be taken back.'), body));
  let d; try { d = await api('api/offers/mine'); } catch (e) { fill(body, errorBox(e)); return; }
  if (S.route.view !== 'offers') return;
  if (!d.offers.length) { fill(body, h('div', { class: 'empty' }, 'You have not offered the family any photo. Select photos and choose “Offer to the family”.')); return; }
  const clear = (ids, what) => act(() => post('api/offers/withdraw', { ids }), { toast: what, after: () => { pollSoon(300); myOffers(); } });
  const became = (o) => `Offered ${fmtWhen(o.at)} as ${MODE[o.mode]}` + (o.state === 'pending' ? ''
    : ` · ${o.state === 'accepted' ? 'accepted' : 'declined'}${o.by ? ` by ${o.by}` : ''}${o.decided_at ? ` ${fmtWhen(o.decided_at)}` : ''}`);
  const answered = d.offers.filter((o) => o.state !== 'pending');
  fill(body,
    answered.length ? h('div', { class: 'toolbar my10' }, h('button', { class: 'pillbtn', onclick: () => clear(answered.map((o) => o.id), 'Answered offers cleared from the list.') }, 'Clear the answered ones')) : null,
    d.offers.map((o) => h('div', { class: 'hrow' },
      o.state === 'accepted' && o.mode === 'move' ? h('span', { class: 'ph' }, icon('check')) : h('img', { src: `thumb/${o.photo}`, alt: '', loading: 'lazy', onclick: () => { location.hash = `#/photos?ids=${o.photo}`; } }),
      h('div', { class: 'hmain' }, h('div', null, o.state === 'pending' ? 'Waiting for an answer' : o.state === 'accepted' ? 'In the family’s library' : 'Declined'), h('div', { class: 'muted' }, became(o))),
      h('button', { class: 'pillbtn small', onclick: () => clear([o.id], o.state === 'pending' ? 'Offer taken back.' : 'Cleared.') }, o.state === 'pending' ? 'Take back' : 'Clear'))));
}

// ---- Settings › Library: where each person's library is (admins)
/** Each person's own library: whose, where on the server, how large. Never what is in it. */
export function peoplesLibraries() {
  const body = h('div', { class: 'muted small' }, 'Loading…');
  const draw = async () => {
    let d; try { d = await api('api/libraries'); } catch (e) { fill(body, e.message); return; }
    const done = (what) => { toast(what); setTimeout(draw, 800); };
    const row = (l) => {
      const inp = h('input', { class: 'einput', value: l.path, style: 'width:340px', 'aria-label': `Where the library of ${l.name || 'a removed account'} is on the server`, onkeydown: (e) => e.stopPropagation() });
      return h('div', null, h('div', null, h('b', null, l.name || 'An account that was removed'),
        h('span', { class: 'muted' }, ` · ${plural(l.photos, 'photo')} · ${fmtBytes(l.bytes)}`)),
        h('div', { style: 'display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin-top:4px' }, inp,
          h('button', { class: 'pillbtn', onclick: async () => { try { await post(`api/libraries/${l.owner}`, { path: inp.value.trim() }); } catch (e) { toastError(e); return; } done('Saved; the library is being read from its new place.'); } }, 'Save'),
          l.account ? null : h('button', { class: 'pillbtn', onclick: async () => {
            if (!await confirmDialog(`Take this library out of ${S.APP_NAME}?\n\nIts account was removed. The ${plural(l.photos, 'photo')} leave ${S.APP_NAME}; the files stay on the server in ${l.path}, to keep or to delete there by hand.`, { ok: 'Take it out', danger: true })) return;
            try { await del(`api/libraries/${l.owner}`); } catch (e) { toastError(e); return; }
            done('The library was taken out; its files are still on the server.');
          } }, 'Remove'),
          h('span', { class: 'muted smaller' }, l.exists ? '' : 'not found on this server')));
    };
    fill(body, d.libraries.length ? h('div', { class: 'stack' }, d.libraries.map(row)) : h('div', null, 'Nobody has opened a library of their own yet.'),
      h('div', { class: 'muted smaller mt6' }, `A new library starts as a folder in ${d.home}.`));
  };
  draw();
  return body;
}
