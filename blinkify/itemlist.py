"""A list of Spotify rows with its own back stack, used by every tab."""

import wx

from blinkify.models import Entry

COLUMNS = [("Name", 320), ("By", 200), ("Details", 220), ("Length", 70)]


class ItemList(wx.Panel):
    """app must provide: run(fn, *args, ok=..., fail=...), activate(panel, view, index, entry),
    item_menu(panel), list_key(panel, event) -> bool (True if handled)."""

    def __init__(self, parent, app, label):
        super().__init__(parent)
        self.app = app
        self.stack = []
        self.heading = wx.StaticText(self, label=label)
        self.list = wx.ListCtrl(self, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        for i, (name, width) in enumerate(COLUMNS):
            self.list.InsertColumn(i, name, width=width)
        self.list.SetLabel(label)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.heading, 0, wx.ALL, 4)
        sizer.Add(self.list, 1, wx.EXPAND | wx.ALL, 4)
        self.SetSizer(sizer)
        self.list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._on_activate)
        self.list.Bind(wx.EVT_LIST_ITEM_SELECTED, self._on_select)
        self.list.Bind(wx.EVT_CONTEXT_MENU, lambda e: self.app.item_menu(self))
        self.list.Bind(wx.EVT_KEY_DOWN, self._on_key)

    # -- navigation -------------------------------------------------------
    @property
    def view(self):
        return self.stack[-1] if self.stack else None

    def set_root(self, view):
        self.stack = [view]
        self._load(view, first=True)

    def push(self, view):
        self._remember_selection()
        self.stack.append(view)
        self._load(view, first=True)
        self.list.SetFocus()

    def back(self):
        if len(self.stack) < 2:
            return False
        self.stack.pop()
        self._render(self.view.selection)
        self.list.SetFocus()
        return True

    def refresh(self):
        v = self.view
        if v is None or v.loading:
            return
        self._remember_selection()
        v.entries, v.next_cursor, v.total, v.loaded = [], 0, None, False
        self._load(v, first=True, keep=v.selection)

    def load_more(self):
        v = self.view
        if v and v.next_cursor is not None and not v.loading and v.loaded:
            self._load(v, first=False, keep=len(v.entries))

    # -- selection --------------------------------------------------------
    def selected_index(self):
        i = self.list.GetFirstSelected()
        if i < 0:
            i = self.list.GetFocusedItem()
        return i

    def selected(self):
        v, i = self.view, self.selected_index()
        if v is None or i < 0 or i >= len(v.entries):
            return None
        return v.entries[i]

    def _remember_selection(self):
        if self.view is not None:
            self.view.selection = max(0, self.selected_index())

    # -- loading ----------------------------------------------------------
    def _load(self, view, first, keep=0):
        view.loading = True
        if first:
            self._show_message("Loading...")
        self._update_heading()

        def ok(result):
            entries, nxt, total = result
            view.entries.extend(entries)
            view.next_cursor, view.total, view.loading, view.loaded = nxt, total, False, True
            if view is self.view:
                self._render(keep)

        def fail(err):
            view.loading = False
            view.loaded = True
            view.next_cursor = None
            if view is self.view:
                self._render(keep, empty=f"Could not load: {err}")
            return False  # let the app report it too

        self.app.run(view.fetch, view.next_cursor or 0, ok=ok, fail=fail)

    def _show_message(self, text):
        self.list.DeleteAllItems()
        self.list.InsertItem(0, text)

    def _row_count(self):
        return self.list.GetItemCount()

    def _render(self, select=0, empty="Nothing here."):
        v = self.view
        focused = self.list.HasFocus()
        self.list.Freeze()
        try:
            self.list.DeleteAllItems()
            for i, e in enumerate(v.entries):
                self._insert(i, e)
            if v.next_cursor is not None:
                done = len(v.entries)
                total = f" of {v.total}" if v.total else ""
                self.list.InsertItem(done, f"Load more ({done}{total} loaded)")
            if not v.entries and v.next_cursor is None:
                self.list.InsertItem(0, empty)
        finally:
            self.list.Thaw()
        self._update_heading()
        count = self._row_count()
        if count:
            select = max(0, min(select, count - 1))
            self.list.Select(select)
            self.list.Focus(select)
            self.list.EnsureVisible(select)
        if focused:
            self.list.SetFocus()

    def _insert(self, i, e):
        self.list.InsertItem(i, e.name)
        for c, text in enumerate(e.cols[:3], start=1):
            if text:
                self.list.SetItem(i, c, str(text))

    def _update_heading(self):
        v = self.view
        if v is None:
            return
        trail = " > ".join(x.title for x in self.stack)
        if v.loading and not v.entries:
            text = f"{trail}, loading"
        elif v.total is not None and v.total != len(v.entries):
            text = f"{trail}, {len(v.entries)} of {v.total}"
        else:
            text = f"{trail}, {len(v.entries)} items"
        self.heading.SetLabel(text)
        self.list.SetLabel(v.title)

    # -- row edits used by playlist actions ------------------------------
    def remove_row(self, i):
        v = self.view
        del v.entries[i]
        if v.total:
            v.total -= 1
        self._render(min(i, len(v.entries) - 1))

    def insert_row(self, i, entry):
        v = self.view
        v.entries.insert(i, entry)
        if v.total is not None:
            v.total += 1
        self._render(i)

    def move_row(self, i, j):
        v = self.view
        v.entries.insert(j, v.entries.pop(i))
        self._render(j)

    def replace_row(self, i, entry: Entry):
        self.view.entries[i] = entry
        self._insert_update(i, entry)

    def _insert_update(self, i, e):
        self.list.SetItem(i, 0, e.name)
        for c, text in enumerate(e.cols[:3], start=1):
            self.list.SetItem(i, c, str(text or ""))

    # -- events -----------------------------------------------------------
    def _on_activate(self, event):
        v, i = self.view, event.GetIndex()
        if v is None:
            return
        if i == len(v.entries) and v.next_cursor is not None:
            self.load_more()
        elif 0 <= i < len(v.entries):
            self._remember_selection()
            self.app.activate(self, v, i, v.entries[i])

    def _on_select(self, event):
        v = self.view
        if v is not None and event.GetIndex() == len(v.entries) and v.next_cursor is not None:
            self.load_more()
        event.Skip()

    def _on_key(self, event):
        key = event.GetKeyCode()
        if key == wx.WXK_BACK and not event.HasAnyModifiers():
            self.back()
            return
        if self.app.list_key(self, event):
            return
        event.Skip()
