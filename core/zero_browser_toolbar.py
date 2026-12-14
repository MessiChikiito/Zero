"""Controles nativos para la ventana WebView2 de Zero."""

from core import ui_theme


def attach_toolbar(window, music_url, navigation_url):
    import ctypes

    from System import Uri
    from System.Drawing import Color, ContentAlignment, Font, Pen, Region, SolidBrush
    from System.Drawing.Drawing2D import GraphicsPath, SmoothingMode
    from System.Windows.Forms import (
        BorderStyle, Button, Cursors, DockStyle, FlatStyle, Keys, Panel, TextBox,
        TextFormatFlags, TextRenderer, ToolTip,
    )

    form = window.native
    view = form.webview

    def px(value):
        return round(value * form.DeviceDpi / 96)

    def color(name):
        return Color.FromArgb(int("ff" + getattr(ui_theme, name)[1:], 16) - (1 << 32))

    panel, surface, text, accent = map(color, ("PANEL", "SURFACE", "TEXT", "ACCENT"))
    border = Color.FromArgb(78, accent)
    muted = Color.FromArgb(185, text)
    disabled = Color.FromArgb(*((getattr(panel, channel) + getattr(text, channel)) // 2
                                for channel in ("R", "G", "B")))
    hover, pressed = Color.FromArgb(36, accent), Color.FromArgb(68, accent)
    icons = Font("Segoe MDL2 Assets", 11)
    body = Font("Segoe UI", 10)

    bar = Panel()
    bar.Dock = DockStyle.Top
    bar.BackColor = panel
    bar.Height = px(64)
    field = Panel()
    field.BackColor = panel
    field.Cursor = Cursors.IBeam
    address = TextBox()
    address.BorderStyle = getattr(BorderStyle, "None")
    address.BackColor = surface
    address.ForeColor = text
    address.Font = body
    address.AccessibleName = "Dirección o búsqueda"
    address.TabIndex = 0
    field.Controls.Add(address)
    tip = ToolTip()

    def rounded_path(width, height):
        path = GraphicsPath()
        size = px(20)
        path.AddArc(0, 0, size, size, 180, 90)
        path.AddArc(width - size, 0, size, size, 270, 90)
        path.AddArc(width - size, height - size, size, size, 0, 90)
        path.AddArc(0, height - size, size, size, 90, 90)
        path.CloseFigure()
        return path

    def button(label, title, action, index, *, icon=True, primary=False):
        control = Button()
        control.Text = label
        control.AccessibleName = title
        control.TabIndex = index
        control.Font = icons if icon else Font("Segoe UI Semibold", 10)
        control.TextAlign = ContentAlignment.MiddleCenter
        control.FlatStyle = FlatStyle.Flat
        control.FlatAppearance.BorderSize = 0
        control.BackColor = surface if primary else panel
        control.ForeColor = accent if primary else text
        control.FlatAppearance.MouseOverBackColor = hover
        control.FlatAppearance.MouseDownBackColor = pressed
        control.Cursor = Cursors.Hand
        control.Click += lambda *_: action()

        def paint_disabled(_sender, event):
            if not control.Enabled:
                event.Graphics.Clear(panel)
                alignment = TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter
                TextRenderer.DrawText(event.Graphics, label, icons, control.ClientRectangle, disabled, alignment)

        if icon:
            control.Paint += paint_disabled
        tip.SetToolTip(control, title)
        bar.Controls.Add(control)
        return control

    def current_url():
        return str(view.Source or "")

    def sync_address():
        address.Text = current_url()
        address.Modified = False

    def navigate(value):
        try:
            url = navigation_url(value, music="music.youtube.com" in current_url())
        except ValueError as exc:
            tip.Show(str(exc), address, 0, address.Height + px(6), 2800)
            address.Focus()
            return
        view.Source = Uri(url)
        view.Focus()

    back = button("\ue72b", "Atrás", view.GoBack, 0)
    forward = button("\ue72a", "Adelante", view.GoForward, 1)
    refresh = button("\ue72c", "Recargar (F5)", view.Reload, 2)
    field.TabIndex = 3
    music = button("YouTube Music", "Abrir YouTube Music", lambda: navigate(music_url), 4,
                   icon=False, primary=True)

    def focus_address(select=True):
        address.Focus()
        if select:
            address.SelectAll()

    def paint_field(_sender, event):
        graphics = event.Graphics
        graphics.SmoothingMode = SmoothingMode.AntiAlias
        width, height = field.ClientSize.Width - 1, field.ClientSize.Height - 1
        if min(width, height) <= px(20):
            return
        with rounded_path(width, height) as path, SolidBrush(surface) as fill, SolidBrush(muted) as glyph:
            graphics.FillPath(fill, path)
            with Pen(accent if address.Focused else border) as outline:
                graphics.DrawPath(outline, path)
            graphics.DrawString("\ue721", icons, glyph, float(px(11)), float(px(11)))

    loading = Panel()
    loading.Dock = DockStyle.Bottom
    loading.Height = max(1, px(1))
    loading.BackColor = border

    def layout(*_):
        bar.Height = px(64)
        # La WebView2 es un control Fill: si se queda así, la barra la tapa y
        # oculta la cabecera de YouTube Music (incluido su buscador). Se le da
        # el área que queda debajo de la barra.
        view.Dock = getattr(DockStyle, "None")
        view.SetBounds(0, bar.Height, form.ClientSize.Width,
                       max(0, form.ClientSize.Height - bar.Height))
        y = px(12)
        row_height = px(40)
        for index, control in enumerate((back, forward, refresh)):
            control.SetBounds(px(14 + 38 * index), y, px(34), row_height)
        right = bar.ClientSize.Width - px(150)
        music.SetBounds(right, y, px(134), row_height)
        field.SetBounds(px(134), y, max(px(150), right - px(146)), row_height)
        address.SetBounds(px(38), (row_height - address.PreferredHeight) // 2,
                          field.Width - px(50), address.PreferredHeight)

    def round_music(*_):
        with rounded_path(music.Width, music.Height) as path:
            music.Region = Region(path)

    def update_navigation(*_):
        back.Enabled = view.CanGoBack
        forward.Enabled = view.CanGoForward
        if not (address.Focused and address.Modified):
            sync_address()

    def navigation_started(*_):
        loading.BackColor = accent

    def navigation_finished(*_):
        loading.BackColor = border
        update_navigation()

    def handle_keys(_sender, event):
        if event.Control and event.KeyCode == Keys.L:
            focus_address()
        elif event.KeyCode == Keys.F5:
            view.Reload()
        elif address.Focused and event.KeyCode == Keys.Enter:
            navigate(address.Text)
        elif address.Focused and event.KeyCode == Keys.Escape:
            sync_address()
            view.Focus()
        else:
            return
        event.SuppressKeyPress = True

    address.GotFocus += lambda *_: field.Invalidate()
    address.LostFocus += lambda *_: field.Invalidate()
    address.Click += lambda *_: address.SelectAll()
    field.Click += lambda *_: focus_address(True)
    field.Paint += paint_field
    view.SourceChanged += update_navigation
    view.NavigationStarting += navigation_started
    view.NavigationCompleted += navigation_finished
    bar.Resize += layout
    form.ClientSizeChanged += layout
    form.KeyPreview = True
    form.KeyDown += handle_keys
    view.KeyDown += handle_keys
    bar.Controls.Add(field)
    bar.Controls.Add(loading)
    music.SizeChanged += round_music
    form.Controls.Add(bar)
    bar.BringToFront()
    layout()
    update_navigation()

    send_message = ctypes.windll.user32.SendMessageW
    send_message.argtypes = (ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_wchar_p)
    send_message(address.Handle.ToInt64(), 0x1501, 1,
                 "Busca en YouTube Music o escribe una dirección")
