/* 控制項統一高度：按鈕、輸入框、數字框、下拉選單都是 24px 內容＋上下各 4px ＝ 32px，邊框都是 1px */
/* Qircuit Studio 基底樣式（液態玻璃風格：漸層背景光＋半透明圓角面板＋膠囊形控制項）。
   雙大括號包住的權杖名稱，會在執行時替換成設計權杖的值。
   樣式片段（snippets）可以用 objectName 與 qcsRole / qcsVariant 屬性覆寫，這些選擇器是公開 API。
   規則：用在 `color:`（文字色）的權杖，必須列在 qcs/app/style/tokens.py 的 CONTRAST_PAIRS，
   這樣才保證對比度（有自動測試檢查）。 */

QMainWindow, QDialog {
    background: qlineargradient(x1: 0, y1: 0, x2: 1, y2: 1,
                                stop: 0 {{color.bg-top}}, stop: 1 {{color.bg-bottom}});
}

QWidget {
    color: {{color.text}};
}

QLabel {
    background: transparent;
    font-family: "{{font.display}}", "{{font.cjk.serif}}", "{{font.sans}}";  /* 內文用襯線字（主題沒指定時 = 介面字）；中文字落到介面字 */
}
QLabel[qcsRole="muted"] {
    color: {{color.text-muted}};
}
QLabel[qcsRole="title"] {
    font-family: "{{font.headline}}", "{{font.display}}", "{{font.cjk.serif}}", "{{font.sans}}";
    font-size: {{font.size.lg}}px;
    font-weight: 600;
}
QLabel[qcsRole="heading"] {
    font-family: "{{font.headline}}", "{{font.display}}", "{{font.cjk.serif}}", "{{font.sans}}";
    font-size: {{font.size.xl}}px;
    font-weight: 600;
}
QLabel[qcsRole="stat-value"] {
    /* 數字要等高等寬（lining + tabular）：襯線字（Georgia 等）的舊式數字高低不齊，所以改用介面無襯線字；
       QSS 沒有 font-variant-numeric，等寬／等高的 OpenType 特性在程式裡設（widgets/odometer.py） */
    font-family: "{{font.figures}}", "{{font.cjk}}";
    font-size: {{font.size.2xl}}px;
    font-weight: 600;
}
QLabel#NumbersMeta {
    font-family: "{{font.figures}}", "{{font.cjk}}";  /* shots／seed／耗時：同上，用等寬數字的字型 */
}
QFrame[qcsRole="stat-card"] {
    background: {{glass.fill-strong}};
    border: 1px solid {{color.border}};
    border-radius: {{radius.lg}}px;
}

/* ── 卡片（玻璃）── */
QFrame[qcsRole="card"] {
    background: transparent;
    border: none;
}
QFrame[qcsRole="card"] QLabel {
    background: transparent;
    border: none;
}

/* ── 閘屬性：沿用外層卡片，欄位上下排；區塊只用細線分隔 ── */
QFrame#InspectorGateSection, QFrame#InspectorVariablesSection {
    background: transparent;
    border: none;
}
QFrame#InspectorVariablesSection {
    border-top: 1px solid {{color.border}};
}
QLabel#InspectorGateTitle, QLabel#InspectorEmptyTitle, QLabel#InspectorVariablesTitle {
    font-family: "{{font.headline}}", "{{font.display}}", "{{font.cjk.serif}}", "{{font.sans}}";
    font-size: {{font.size.base}}px;
    font-weight: 600;
}
QLabel#InspectorEmptyHint, QLabel#InspectorVariableHint,
QLabel#InspectorFieldLabel, QLabel#InspectorParamLabel, QLabel#InspectorParamUnit,
QLabel#InspectStepLabel, QLabel#InspectStatus {
    color: {{color.text-muted}};
    font-size: {{font.size.sm}}px;
}
QLabel#InspectorVariableName {
    font-weight: 600;
}
QComboBox#AngleUnitBox, QLineEdit[inspectorParam="true"] {
    border-radius: {{radius.md}}px;
}
QPushButton#InspectorRemoveVariable {
    min-height: {{control.height.xs}}px;
    padding: 2px {{space.3}}px;
    color: {{color.text-muted}};
    background: transparent;
    border: none;
    border-radius: {{radius.sm}}px;
}
QPushButton#InspectorRemoveVariable:hover {
    color: {{color.text}};
    background: {{glass.hover}};
}
QPushButton#InspectorRemoveVariable:pressed {
    background: {{glass.pressed}};
}

/* ── 選單列與選單 ── */
QMenuBar {
    background: transparent;
    padding: {{space.1}}px {{space.3}}px 0 {{space.3}}px;  /* 上面只留 space.1（原本 space.2）：標題列太高，離第一排面板太遠 */
}
QMenuBar::item {
    background: transparent;
    padding: {{space.1}}px {{space.3}}px;
    border-radius: {{radius.pill}}px;
}
QMenuBar::item:selected {
    background: {{glass.hover}};
    color: {{color.text}};
}
QMenu {
    background: {{color.surface-raised}};
    border: 1px solid {{color.border}};
    border-radius: {{radius.lg}}px;
    padding: {{space.2}}px;
}
QMenu::item {
    padding: {{space.2}}px {{space.6}}px {{space.2}}px {{space.4}}px;
    border-radius: {{radius.md}}px;
    margin: 1px 0;
}
/* 圖示離高亮那一條的左緣要有一段距離（原本貼著邊） */
QMenu::icon {
    padding-left: {{space.4}}px;
}
QMenu::item:selected {
    background: {{color.accent}};
    color: {{color.on-accent}};
}
QMenu::item:disabled {
    color: {{color.text-disabled}};
}
QMenu::separator {
    height: 1px;
    background: {{color.border}};
    margin: {{space.1}}px {{space.3}}px;
}

/* ── 按鈕（膠囊形）── */
QPushButton {
    min-height: {{control.height.md}}px;
    background: {{glass.fill-strong}};
    border: 1px solid {{color.border-strong}};
    border-radius: {{radius.pill}}px;
    padding: {{control.pad-y}}px {{space.4}}px;
}
/* 只有一個符號的按鈕（例如雜訊規則的 ↑ ↓）：左右內距縮小，接近正方形。
   文字說明放在工具提示與無障礙名稱（程式設定） */
QPushButton[qcsRole="icon"] {
    padding-left: {{space.2}}px;
    padding-right: {{space.2}}px;
}
/* 帶選單的按鈕：箭頭和下拉選單一樣是 ▾，放在右邊中間，右側內距留給它（不然字會被切） */
QPushButton::menu-indicator {
    image: url("{{icon.chevron-down}}");
    width: {{indicator.size.sm}}px;
    height: {{indicator.size.sm}}px;
    subcontrol-origin: padding;
    subcontrol-position: center right;
    right: {{space.2.5}}px;
}
QPushButton[qcsHasMenu="true"] {
    padding-right: {{button.menu-pad}}px;
}
/* 互動狀態（全介面統一）：滑過＝淡灰底、按下＝深一階的灰（glass.pressed）、停用＝淡字淡框。
   強調色只留給「主要動作、已選、焦點」，一般按鈕滑過、按下都不變藍 */
QPushButton:hover {
    background: {{glass.hover}};
    color: {{color.text}};
}
QPushButton:pressed {
    background: {{glass.pressed}};
    color: {{color.text}};
}
QPushButton:disabled {
    color: {{color.text-disabled}};
    border-color: {{color.border}};
}
QPushButton::menu-indicator:disabled {
    image: url("{{icon.chevron-down-disabled}}");
}
QPushButton[qcsVariant="primary"] {
    background: {{color.accent}};
    color: {{color.on-accent}};
    border: none;
    font-weight: 600;
}
QPushButton[qcsVariant="primary"]:pressed {
    background: {{color.accent-pressed}};
}
/* 停用：淡灰底（和輸入框同一個底色），停用字在上面至少 3:1。
   以前用 color.border 當底色，淺色主題上停用字只有約 2，高對比主題的 border 是深灰、字幾乎看不到 */
QPushButton[qcsVariant="primary"]:disabled {
    background: {{glass.hover}};
    color: {{color.text-disabled}};
}

/* ── 輸入（像 Safari 網址列的圓潤輸入框）── */
/* 外框用 color.input-border：深色的一般主題比 border-strong 淡（一個面板很多輸入框時不刺眼），
   淺色與高對比主題就是 border-strong。焦點環 2 px、平常 1 px，所以有焦點時內距少 1 px（*.ring），
   字不會往內跳一格 */
QLineEdit {
    min-height: {{control.height.md}}px;
    background: {{glass.hover}};
    border: 1px solid {{color.input-border}};
    border-radius: {{radius.pill}}px;
    padding: {{input.pad-y}}px {{space.4}}px;
    selection-background-color: {{color.accent}};
    selection-color: {{color.on-accent}};
}
QPlainTextEdit, QTextEdit {
    background: {{glass.hover}};
    border: 1px solid {{color.input-border}};
    border-radius: {{radius.lg}}px;
    padding: {{space.2}}px {{space.3}}px;
    selection-background-color: {{color.accent}};
    selection-color: {{color.on-accent}};
}
QLineEdit:focus {
    border: 2px solid {{color.focus-ring}};
    padding: {{input.pad-y.ring}}px {{space.4.ring}}px;
}
QPlainTextEdit:focus, QTextEdit:focus {
    border: 2px solid {{color.focus-ring}};
    padding: {{space.2.ring}}px {{space.3.ring}}px;
}
QPlainTextEdit[qcsRole="code"], QTextEdit[qcsRole="code"] {
    font-family: "{{font.mono}}", "SF Mono", "JetBrains Mono", "Cascadia Mono", Consolas, monospace;
}

/* ── 清單 ── */
QListWidget, QListView {
    background: transparent;
    border: none;
    outline: none;
}
QListWidget::item {
    padding: {{space.2}}px {{space.3}}px;
    border-radius: {{radius.md}}px;
}
QListWidget::item:hover {
    background: {{glass.hover}};
}
QListWidget::item:selected {
    background: {{color.accent}};
    color: {{color.on-accent}};
}

/* ── 狀態列、提示 ── */
QStatusBar {
    background: transparent;
    color: {{color.text-muted}};
}
QStatusBar::item {
    border: none;
}
QToolTip {
    background: {{color.surface-raised}};
    color: {{color.text}};
    border: 1px solid {{color.border}};
    border-radius: {{radius.md}}px;
    padding: {{space.1}}px {{space.3}}px;
}

/* ── 捲軸（細長膠囊）── */
QScrollBar:vertical {
    background: transparent;
    width: {{scrollbar.width}}px;
    margin: {{space.1}}px 2px;
}
QScrollBar:horizontal {
    background: transparent;
    height: {{scrollbar.width}}px;
    margin: 2px {{space.1}}px;
}
QScrollBar::handle:vertical {
    background: {{color.border-strong}};
    border-radius: {{scrollbar.handle-radius}}px;
    min-height: {{scrollbar.handle-min}}px;
}
QScrollBar::handle:horizontal {
    background: {{color.border-strong}};
    border-radius: {{scrollbar.handle-radius}}px;
    min-width: {{scrollbar.handle-min}}px;
}
QScrollBar::handle:hover {
    background: {{color.text-muted}};
}
QScrollBar::add-line, QScrollBar::sub-line {
    width: 0;
    height: 0;
}
QScrollBar::add-page, QScrollBar::sub-page {
    background: transparent;
}

/* ── 命令面板（像 Spotlight 的浮動玻璃）── */
QDialog#CommandPalette {
    background: {{color.surface-raised}};
    border: 1px solid {{color.border-strong}};
    border-radius: {{radius.xl}}px;
}
QDialog#CommandPalette QLineEdit {
    font-size: {{font.size.lg}}px;
}
QDialog#CommandPalette QListWidget {
    background: transparent;
}
QLabel#PaletteMeta {
    color: {{color.text-muted}};
}
QLabel#PaletteTitle[qcsSelected="true"], QLabel#PaletteMeta[qcsSelected="true"] {
    color: {{color.on-accent}};
}

/* ── 面板停靠（QtAds）：每個面板是浮在漸層上的圓角玻璃，面板之間留縫 ── */
ads--CDockManager {
    background: transparent;
}
ads--CDockContainerWidget {
    background: transparent;
}
QSplitter::handle, ads--CDockSplitter::handle {
    background: transparent;
}
QSplitter::handle:horizontal, ads--CDockSplitter::handle:horizontal {
    width: {{space.2}}px;
}
QSplitter::handle:vertical, ads--CDockSplitter::handle:vertical {
    height: {{space.2}}px;
}
/* 滑鼠移到分隔線上（面板之間的縫）就亮起一條主色線，讓人看得出這裡可以拖曳調整大小；
   平常是透明的，保持面板之間乾淨的縫。線兩端各縮進 24px，不要頂到卡片的圓角 */
QSplitter::handle:vertical:hover, ads--CDockSplitter::handle:vertical:hover,
QSplitter::handle:vertical:pressed, ads--CDockSplitter::handle:vertical:pressed {
    background: {{color.accent}};
    margin: 3px {{space.6}}px;
    border-radius: 1px;
}
QSplitter::handle:horizontal:hover, ads--CDockSplitter::handle:horizontal:hover,
QSplitter::handle:horizontal:pressed, ads--CDockSplitter::handle:horizontal:pressed {
    background: {{color.accent}};
    margin: {{space.6}}px 3px;
    border-radius: 1px;
}
ads--CDockSplitter {
    background: transparent;
}
/* 版面：每個面板＝上方一顆膠囊分頁 + 下方一張黑底、主色細框的圓角卡片（區域本身不畫框） */
ads--CDockAreaWidget {
    background: transparent;
    border: none;
}
ads--CDockAreaTitleBar {
    background: transparent;
}
ads--CDockAreaTabBar, ads--CDockAreaTabBar QWidget#tabsContainerWidget {
    background: transparent;
    border: none;
}
/* 分頁離面板邊緣的距離＝面板之間的縫（space.2）＝內容離邊緣的距離，全部等距 */
ads--CDockAreaTabBar {
    margin: 0;
}
ads--CDockWidgetTab QPushButton#tabCloseButton {
    background: transparent;
    border: none;
    padding: 0;
    min-width: {{indicator.size.lg}}px;
    max-width: {{indicator.size.lg}}px;
    min-height: {{indicator.size.lg}}px;
    max-height: {{indicator.size.lg}}px;
    border-radius: {{indicator.radius.lg}}px;
    font-size: {{font.size.lg}}px;
    color: {{color.text-muted}};
}
ads--CDockWidgetTab QPushButton#tabCloseButton:hover {
    background: {{glass.hover}};
    color: {{color.text}};
}
ads--CDockWidgetTab QPushButton#tabCloseButton:pressed {
    background: {{glass.pressed}};
    color: {{color.text}};
}
ads--CTitleBarButton {
    background: transparent;
    border: none;
}
ads--CTitleBarButton:hover {
    background: {{glass.hover}};
    border-radius: {{radius.sm}}px;
}
/* 分頁像 Safari：形狀（圓角底色）由 DockingHost 的 RoundedTabPainter 自己畫，
   因為 Qt 的 QSS 圓角在這種高度很矮的元件上會退回方角；這裡只管間距 */
ads--CDockWidgetTab {
    background: transparent;
    border: none;
    margin: 0 2px;
    /* 上 3／下 1（總共仍是 4，頁籤高度不變）：實測文字筆畫離頁籤上緣線 4.4 px、離下方卡片上緣線 7.3 px，
       文字偏高；上多 1 下少 1，兩邊就差不多等距（左右本來就對稱：左 27.6、右 28.4） */
    padding: 3px {{space.4}}px 1px {{space.4}}px;
}
ads--CDockWidgetTab QLabel {
    color: {{color.text-muted}};
}
ads--CDockWidgetTab[activeTab="true"] QLabel {
    color: {{color.text}};
}
ads--CDockWidget {
    background: {{color.bg}};
    border: none;  /* 外框由 FolderOutline 畫（卡片＋分頁連成一條線） */
}

/* ── 布洛赫球的懸停資訊卡（滑鼠移到球上才出現）：標題＋狀態徽章、X Y Z 三個小格、幾列說明 ── */
/* 卡片本身的外框與底色是程式自己畫的（半透明視窗，Qt 不畫樣式表的背景），
   用權杖 color.card、color.border-strong、radius.md 調整；裡面的標籤、徽章、小格才走樣式表 */
QFrame#BlochTip QLabel {
    background: transparent;
    border: none;
}
QLabel#BlochTipTitle {
    font-size: {{font.size.sm}}px;
    font-weight: 600;
}
QLabel#BlochTipBadge {
    color: {{color.text-muted}};
    border: 1px solid {{color.border-strong}};
    border-radius: {{radius.pill}}px;
    padding: 0px {{space.2}}px;
    font-size: {{font.size.xs}}px;
}
QLabel#BlochTipBadge[qcsKind="pure"] {
    color: {{color.success}};
    border-color: {{color.success}};
}
QLabel#BlochTipBadge[qcsKind="mixed"] {
    color: {{color.warning}};
    border-color: {{color.warning}};
}
QFrame#BlochTipCell {
    background: {{color.surface}};
    border: none;
    border-radius: {{radius.sm}}px;
}
QFrame#BlochTipCell QLabel {
    background: transparent;
}
QLabel#BlochTipAxis {
    color: {{color.text-muted}};
    font-size: {{font.size.xs}}px;
}
QLabel#BlochTipValue {
    font-size: {{font.size.xs}}px;
    font-weight: 600;
}
QLabel#BlochTipRowLabel, QLabel#BlochTipRowValue {
    font-size: {{font.size.sm}}px;
}
QLabel#BlochTipRowLabel {
    color: {{color.text-muted}};
}

/* ── 圓角提示框（widgets/rounded_tip.py）：底色與外框同樣是程式自己畫的，這裡只管文字 ── */
QWidget#RoundedTip QLabel {
    background: transparent;
    border: none;
}
QLabel#RoundedTipTitle {
    font-size: {{font.size.sm}}px;
    font-weight: 600;
}
QLabel#RoundedTipBody {
    color: {{color.text-muted}};
    font-size: {{font.size.sm}}px;
}

/* ── 閘清單的方塊：玻璃膠囊上蓋一層低飽和的類別色（在 GateTile.paintEvent 畫）；無外框，
   按下才整顆填色，選取中用 2 px 外框，高對比主題的外框也在 paintEvent 畫 ── */
QLabel#GateGroupHeading {
    font-size: {{font.size.sm}}px;
    padding-top: {{space.2.5}}px;
}
QToolButton[qcsGate] {
    padding: 0px;
    background: {{glass.fill-strong}};
    border: 1px solid transparent;
    border-radius: {{radius.lg}}px;
    font-weight: 600;
    font-size: {{font.size.sm}}px;
}
/* 滑過的類別色底在 paintEvent 畫（較濃的 TINT_HOVER），這裡不換底色也不加外框 */
QToolButton[qcsGate]:hover {
    background: {{glass.fill-strong}};
}
/* 準備放置（按下、拖曳中）＝紫色填滿 */
QToolButton[qcsGate]:pressed {
    background: {{color.accent}};
    color: {{color.on-accent}};
}
/* 電路裡目前選取的閘（這種閘）＝紫色外框；「已使用」的小紫點在程式裡畫，兩者不同 */
QToolButton[qcsGate][qcsPicked="true"] {
    border: 2px solid {{color.accent}};
}
/* 不能用（電路的位元數不夠這個閘）：降低對比，不能互動 */
QToolButton[qcsGate]:disabled {
    background: transparent;
    color: {{color.text-disabled}};
    border: 1px dashed {{color.border}};
}

/* 類別色：按下時整顆填成該類別色（文字用 gate.*.on，保證對比）；選取中的閘用類別色粗框 */
QToolButton[qcsGate="pauli"]:pressed {
    background: {{gate.pauli}};
    color: {{gate.pauli.on}};
    border: 1px solid {{gate.pauli}};
}
QToolButton[qcsGate="pauli"][qcsPicked="true"] {
    border: 2px solid {{gate.pauli}};
}
QToolButton[qcsGate="clifford"]:pressed {
    background: {{gate.clifford}};
    color: {{gate.clifford.on}};
    border: 1px solid {{gate.clifford}};
}
QToolButton[qcsGate="clifford"][qcsPicked="true"] {
    border: 2px solid {{gate.clifford}};
}
QToolButton[qcsGate="phase"]:pressed {
    background: {{gate.phase}};
    color: {{gate.phase.on}};
    border: 1px solid {{gate.phase}};
}
QToolButton[qcsGate="phase"][qcsPicked="true"] {
    border: 2px solid {{gate.phase}};
}
QToolButton[qcsGate="rotation"]:pressed {
    background: {{gate.rotation}};
    color: {{gate.rotation.on}};
    border: 1px solid {{gate.rotation}};
}
QToolButton[qcsGate="rotation"][qcsPicked="true"] {
    border: 2px solid {{gate.rotation}};
}
QToolButton[qcsGate="multi"]:pressed {
    background: {{gate.multi}};
    color: {{gate.multi.on}};
    border: 1px solid {{gate.multi}};
}
QToolButton[qcsGate="multi"][qcsPicked="true"] {
    border: 2px solid {{gate.multi}};
}
QToolButton[qcsGate="measure"]:pressed {
    background: {{gate.measure}};
    color: {{gate.measure.on}};
    border: 1px solid {{gate.measure}};
}
QToolButton[qcsGate="measure"][qcsPicked="true"] {
    border: 2px solid {{gate.measure}};
}
QToolButton[qcsGate="custom"]:pressed {
    background: {{gate.custom}};
    color: {{gate.custom.on}};
    border: 1px solid {{gate.custom}};
}
QToolButton[qcsGate="custom"][qcsPicked="true"] {
    border: 2px solid {{gate.custom}};
}
QToolButton[qcsGate]:disabled {
    background: transparent;
    color: {{color.text-disabled}};
    border: 1px dashed {{color.border}};
}

/* 外觀設定：固定底列以細線和可捲動內容分開；焦點不改變按鈕尺寸。 */
QDialog#AppearanceDialog QLabel {
    font-family: "{{font.sans}}", "{{font.cjk}}", "{{font.ui}}";
}
QToolButton#AppearanceThemeMenu {
    font-size: {{font.size.xl}}px;
    border: 1px solid {{color.border}};
    background: {{color.card}};
    border-radius: {{radius.md}}px;
}
QToolButton#AppearanceThemeMenu::menu-indicator {
    image: none;
    width: 0;
}
QToolButton#AppearanceThemeMenu:hover, QToolButton#AppearanceThemeMenu:focus {
    border-color: {{color.focus-ring}};
}
QFrame#AppearanceDivider {
    border: none;
    background: {{color.border}};
}
QPushButton#AppearanceConfirm {
    border: 1px solid transparent;
}
QPushButton#AppearanceConfirm:focus {
    border-color: {{color.on-accent}};
}
QPushButton#AppearanceResetAll:focus {
    border-color: {{color.focus-ring}};
}

/* 還原預設是次要操作，保留鍵盤焦點框。 */
QPushButton#SettingReset {
    background: transparent;
    color: {{color.text-muted}};
    border: 1px solid transparent;
}
QPushButton#SettingReset:hover {
    background: {{glass.hover}};
}
QPushButton#SettingReset:focus {
    border-color: {{color.focus-ring}};
}
QPushButton#SettingReset:disabled {
    color: {{color.text-disabled}};
}

/* ── 分段按鈕（iOS 的分段控制：測量基底 Z / X、計數 / 機率）── */
QPushButton[qcsRole="segment"] {
    background: {{glass.fill-strong}};
    border: 1px solid {{color.border-strong}};
    border-radius: 0;
    padding: {{space.1}}px {{space.4}}px;
}
QPushButton[qcsRole="segment"][qcsSegment="first"] {
    border-top-left-radius: {{radius.pill}}px;
    border-bottom-left-radius: {{radius.pill}}px;
}
QPushButton[qcsRole="segment"][qcsSegment="last"] {
    border-top-right-radius: {{radius.pill}}px;
    border-bottom-right-radius: {{radius.pill}}px;
}
/* 分段按鈕自己的底色比一般按鈕的滑過、按下晚寫，會把它們蓋掉，所以這裡要再寫一次。
   以前按住「沒選的那一段」時，底色被蓋回白色、字卻是按下用的白字，整個字消失 */
QPushButton[qcsRole="segment"]:hover {
    background: {{glass.hover}};
}
QPushButton[qcsRole="segment"]:pressed {
    background: {{glass.pressed}};
    color: {{color.text}};
}
/* 已選放在滑過、按下之後（同權重時後寫的贏）：已選的那一段滑過、按下都維持強調色 */
QPushButton[qcsRole="segment"]:checked {
    background: {{color.accent}};
    color: {{color.on-accent}};
    border-color: {{color.accent}};
}
QPushButton[qcsRole="segment"]:checked:pressed {
    background: {{color.accent-pressed}};
}
QPushButton[qcsRole="segment"]:disabled {
    color: {{color.text-disabled}};
    border-color: {{color.border}};
}
/* 已選但停用：拿掉強調色，改用中性的「深一階」底色（和按下同一個），還分得出選的是哪一段。
   用 color.border 當底色時，深色主題和沒選的那一段幾乎一樣（對比 1.03），高對比深色上字幾乎看不到。
   字用次要文字色：停用字在這個較深的底色上不到 3:1；也順便標出「選的是這一段」 */
QPushButton[qcsRole="segment"]:checked:disabled {
    background: {{glass.pressed}};
    color: {{color.text-muted}};
    border-color: {{color.border}};
}

/* ── 逐步檢視的時間軸按鈕（⏮ ◀ ⏵ ▶ ⏭）── */
QToolButton[qcsRole="transport"] {
    background: {{glass.fill-strong}};
    border: 1px solid {{color.border-strong}};
    border-radius: {{radius.pill}}px;
    padding: {{space.1}}px {{space.2}}px;
    min-width: {{control.height.sm}}px;
}
QToolButton[qcsRole="transport"]:hover {
    background: {{glass.hover}};
}
QToolButton[qcsRole="transport"]:pressed {
    background: {{glass.pressed}};
}
QToolButton[qcsRole="transport"]:disabled {
    color: {{color.text-disabled}};
    border-color: {{color.border}};
}

/* ── 輸入控制項 ── */
QSpinBox, QDoubleSpinBox, QComboBox {
    background: {{glass.hover}};
    border: 1px solid {{color.input-border}};
    border-radius: {{radius.pill}}px;
    padding: {{input.pad-y}}px {{space.3}}px;
    min-height: {{control.height.md}}px;
    selection-background-color: {{color.accent}};
    selection-color: {{color.on-accent}};
}
QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border: 2px solid {{color.focus-ring}};
    padding: {{input.pad-y.ring}}px {{space.3.ring}}px;
}
/* 數字框的右內距只留到上下箭頭小膠囊為止（小膠囊離外框 stepper.inset）：再多留，數字框的最小寬度
   會白白多出幾 px，窄的面板（雜訊面板 365 px）就放不下 */
QSpinBox, QDoubleSpinBox {
    padding-right: {{stepper.inset}}px;
}
QSpinBox:focus, QDoubleSpinBox:focus {
    padding-right: {{stepper.inset.ring}}px;
}
/* 下拉箭頭那一塊：不畫自己的框與底色，不然右邊會露出方角（外框的圓角只管得到外框） */
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: {{combo.arrow-width}}px;
    border: none;
    background: transparent;
}
QComboBox::down-arrow {
    /* 路徑一定要加引號：暫存資料夾的路徑可能含大括號、空白等字元（例如使用者名稱），不加引號時
       Qt 會把整份樣式表丟掉（只印一行警告），介面整個失去樣式 */
    image: url("{{icon.chevron-down}}");
    width: {{indicator.size.sm}}px;
    height: {{indicator.size.sm}}px;
}
QComboBox QAbstractItemView {
    background: {{color.surface-raised}};
    border: 1px solid {{color.border}};
    border-radius: {{radius.md}}px;
    padding: {{space.1}}px;
    selection-background-color: {{color.accent}};
    selection-color: {{color.on-accent}};
}
/* 非編輯式下拉清單：用清單而非蓋住輸入框的選單，保留原生導覽。 */
QComboBox[qcsRoundedChoice="true"] {
    combobox-popup: 0;
}
QComboBox[qcsRoundedChoice="true"] QAbstractItemView {
    border-radius: {{radius.lg}}px;
    padding: {{space.1.5}}px;
    outline: none;
}
QComboBox[qcsRoundedChoice="true"] QAbstractItemView::item {
    min-height: {{control.height.sm}}px;
    border: 1px solid transparent;
    border-radius: {{radius.sm}}px;
    margin: 1px;
    padding: {{space.1.5}}px {{space.3}}px;
}
QComboBox[qcsRoundedChoice="true"] QAbstractItemView::item:selected {
    background: {{color.accent-container}};
    color: {{color.on-accent-container}};
    border-color: {{color.accent-text}};
}
QComboBox[qcsRoundedChoice="true"] QAbstractItemView::item:hover:!selected {
    background: {{glass.hover}};
}
QComboBox[qcsRoundedChoice="true"] QScrollBar:vertical {
    width: {{scrollbar.width}}px;
    margin: {{space.1}}px 2px;
}
QComboBox[qcsRoundedChoice="true"] QScrollBar::handle:vertical {
    background: {{color.text-muted}};
}
QCheckBox {
    spacing: {{space.2}}px;
    background: transparent;
}
/* 明確畫出方框：未勾選＝空框，勾選＝填滿主色＋打勾（不能只靠顏色分辨勾了沒有）。
   勾是主題引擎用對比夠的顏色畫成的小圖（icon.check*），和填色成對 */
QCheckBox::indicator, QTableView::indicator {
    width: {{indicator.size.md}}px;
    height: {{indicator.size.md}}px;
    border: 2px solid {{color.text-muted}};
    border-radius: {{radius.xs}}px;
    background: transparent;
}
QCheckBox::indicator:hover {
    border-color: {{color.text}};
}
QCheckBox::indicator:checked, QTableView::indicator:checked {
    background: {{color.accent}};
    border-color: {{color.accent}};
    image: url("{{icon.check}}");
}
QCheckBox::indicator:focus {
    border-color: {{color.focus-ring}};
}

/* ── 分頁、表格、進度條、工具列 ── */
QTabWidget::pane {
    border: none;
}
QTabBar::tab {
    padding: {{space.2}}px {{space.4}}px;
    margin: {{space.1}}px 2px;
    background: transparent;
    color: {{color.text-muted}};
    border-radius: {{radius.pill}}px;
}
QTabBar::tab:hover {
    background: {{glass.fill-strong}};
}
QTabBar::tab:selected {
    color: {{color.text}};
    background: {{glass.hover}};
    border: 1px solid {{glass.border}};
}
QTableWidget {
    background: {{glass.fill-strong}};
    gridline-color: {{color.border}};
    border: none;
    border-radius: {{radius.lg}}px;
    /* 表頭與格子的底色是方形的：內縮 inset.lg，方角才不會超出圓角（見 tokens.py） */
    padding: {{inset.lg}}px;
    selection-background-color: {{color.accent}};
    selection-color: {{color.on-accent}};
}
QTableWidget::item {
    padding: 0px {{table.pad}}px;
}
/* 表頭小一號、淡一階、不加粗：先看到資料，再看到欄名。左右內距和格子配成一對，欄名才會和內容切齊 */
QHeaderView {
    background: transparent;
}
QHeaderView::section {
    background: transparent;
    color: {{color.text-muted}};
    font-size: {{font.size.sm}}px;
    font-weight: 500;
    border: none;
    padding: {{space.1}}px {{table.head-pad}}px;
}
QHeaderView::section:horizontal {
    border-bottom: 1px solid {{color.border}};
}
/* 直排表頭是每一列的名稱，屬於內容：和格子一樣大、一樣深 */
QHeaderView::section:vertical {
    color: {{color.text}};
    font-size: {{font.size.base}}px;
    font-weight: 400;
}
/* 套用了圓角列選取的表格（widgets/rounded_rows.py）：選取底色由繪製器畫成圓角的一整條，
   樣式表這一層不能再畫一次方形的（它畫在繪製器的下面，會從圓角外面露出來） */
QTableWidget[qcsRoundedRows="true"] {
    selection-background-color: transparent;
}
/* 結果面板上方的狀態標籤（widgets/step_banner.py）：這張圖現在看的是哪個狀態。
   逐步檢視同步中（kind=step）用強調色的底，含雜訊（kind=noisy）用警告色的框，一眼就分得出來。
   選擇器要帶 #StepBanner：卡片裡有一條 `QFrame[qcsRole="card"] QLabel { border: none }`，
   優先度比單純的屬性選擇器高，不加的話框線會被它蓋掉 */
QWidget#StepBanner QLabel[qcsRole="chip"] {
    background: transparent;
    color: {{color.text-muted}};
    border: 1px solid {{color.border-strong}};
    /* 標籤只有約 20 px 高：圓角超過高度的一半時 Qt 會整個退回方角（radius.pill 是 14），
       所以用小圓角 */
    border-radius: {{radius.sm}}px;
    padding: 1px {{space.2}}px;
    font-size: {{font.size.xs}}px;
}
QWidget#StepBanner QLabel[qcsRole="chip"][qcsKind="step"] {
    background: {{color.accent-container}};
    color: {{color.on-accent-container}};
    border-color: {{color.accent}};
}
QWidget#StepBanner QLabel[qcsRole="chip"][qcsKind="noisy"] {
    color: {{color.warning}};
    border-color: {{color.warning}};
}
/* 表格左上角（直排與橫排表頭交會的那一格）：不處理的話 Qt 畫一個有漸層與底線的方塊，蓋在圓角上。
   捲動區域兩條捲軸交會的角落同理 */
QTableCornerButton::section {
    background: transparent;
    border: none;
}
QAbstractScrollArea::corner {
    background: transparent;
    border: none;
}
/* 滑桿：細軌道、圓形把手。沒定義的話 Qt 畫方形的把手，在圓角的介面裡很突兀。
   把手的圓角必須剛好是邊長（16）的一半 8：超過的話 Qt 會退回方角。不隨 radius.* 變：圓角設成 0 的主題（Emerald）也用圓形把手比較好抓 */
QSlider::groove:horizontal {
    height: {{slider.track}}px;
    background: {{color.border-strong}};
    border-radius: 2px;
}
QSlider::sub-page:horizontal {
    background: {{color.accent}};
    border-radius: 2px;
}
QSlider::handle:horizontal {
    width: {{indicator.size.md}}px;
    height: {{indicator.size.md}}px;
    margin: {{slider.handle-margin}}px 0;
    background: {{color.accent}};
    border: 2px solid {{color.card}};
    border-radius: {{indicator.radius.md}}px;
}
QSlider::handle:horizontal:disabled {
    background: {{color.text-disabled}};
}
/* 停用時填滿的部分也拿掉強調色（程式內建的滑桿是 AppleSlider 自己畫，這條給外掛用的一般 QSlider） */
QSlider::sub-page:horizontal:disabled {
    background: {{color.text-disabled}};
}
QSlider::groove:vertical {
    width: {{slider.track}}px;
    background: {{color.border-strong}};
    border-radius: 2px;
}
QSlider::handle:vertical {
    width: {{indicator.size.md}}px;
    height: {{indicator.size.md}}px;
    margin: 0 {{slider.handle-margin}}px;
    background: {{color.accent}};
    border: 2px solid {{color.card}};
    border-radius: {{indicator.radius.md}}px;
}
/* 進度條：和滑桿的軌道一樣細（4 px），蘋果的畫法；沒有把手，因為不能拉 */
QProgressBar {
    background: {{color.border-strong}};
    border: none;
    border-radius: 2px;
    max-height: {{slider.track}}px;
}
QProgressBar::chunk {
    background: {{color.accent}};
    border-radius: 2px;
}

/* 工具列面板：四個圖示按鈕，和其他卡片一樣是浮起的圓角玻璃 */
QToolButton#ToolbarButton {
    background: transparent;
    border: none;
    border-radius: {{control.radius.sm}}px;  /* 按鈕高 22：半徑不能超過一半，否則 Qt 會畫成方的 */
    padding: 0 {{space.3}}px;
}
QToolButton#ToolbarButton:hover {
    background: {{glass.hover}};
}
QToolButton#ToolbarButton:pressed {
    background: {{glass.pressed}};
}
QToolButton#ToolbarButton:disabled {
    color: {{color.text-disabled}};
}
QToolButton[qcsVariant="primary"] {
    background: {{color.accent}};
    color: {{color.on-accent}};
    font-weight: 600;
}
QToolButton#ToolbarButton[qcsVariant="primary"], QToolButton#ToolbarButton[qcsVariant="primary"]:hover {
    background: {{color.accent}};
    color: {{color.on-accent}};
}
QToolButton#ToolbarButton[qcsVariant="primary"]:pressed {
    background: {{color.accent-pressed}};
}
QLabel[qcsRole="success"] {
    color: {{color.success}};
}
QLabel[qcsRole="warning"] {
    color: {{color.warning}};
}
/* 不合法輸入的原因：和紅框（[qcsState="invalid"]）同一個顏色，看得出是在說那一格 */
QLabel[qcsRole="error"] {
    color: {{color.error}};
}
QGraphicsView {
    background: transparent;  /* 圓角底色由 CircuitView.drawBackground 畫 */
    border: none;
}

/* 面板內容：捲動區與面板都透明，圓角面板的角才不會被方形底色蓋住 */
QScrollArea#dockWidgetScrollArea {
    background: transparent;
    border: none;
}

/* 功能區右上角的工作區切換（ToolbarModes）與介面模式膠囊（ToolbarUiMode）：比一般的分段鈕矮一點，才放得進分頁列、不會被切到下緣 */
QWidget#ToolbarModes QPushButton[qcsRole="segment"],
QWidget#ToolbarUiMode QPushButton[qcsRole="segment"] {
    padding: 0 {{space.3}}px;
    min-height: 0;
}
QWidget#ToolbarModes QPushButton[qcsSegment="first"],
QWidget#ToolbarUiMode QPushButton[qcsSegment="first"] {
    border-top-left-radius: {{control.radius.sm}}px;
    border-bottom-left-radius: {{control.radius.sm}}px;
}
QWidget#ToolbarModes QPushButton[qcsSegment="last"],
QWidget#ToolbarUiMode QPushButton[qcsSegment="last"] {
    border-top-right-radius: {{control.radius.sm}}px;
    border-bottom-right-radius: {{control.radius.sm}}px;
}

/* 功能區（Word 式）：上面一排分頁，點哪個就在下面的長方形展開那個分頁的按鈕群組 */
QWidget#Ribbon, QWidget#RibbonTabRow, QWidget#RibbonPages, QWidget#RibbonPage, QWidget#RibbonGroup {
    background: transparent;
}
QToolButton#RibbonTab {
    background: transparent;
    border: none;
    border-radius: 0;
    color: {{color.text-muted}};
    padding: {{space.1}}px {{space.3}}px;
}
QToolButton#RibbonTab:hover {
    background: {{glass.hover}};
    border-top-left-radius: {{radius.sm}}px;
    border-top-right-radius: {{radius.sm}}px;
}
QToolButton#RibbonTab:pressed {
    background: {{glass.pressed}};
    border-top-left-radius: {{radius.sm}}px;
    border-top-right-radius: {{radius.sm}}px;
}
QToolButton#RibbonTab:checked {
    color: {{color.text}};
    font-weight: 600;
}
QToolButton#RibbonCollapse {
    background: transparent;
    border: none;
    border-radius: {{control.radius.sm}}px;  /* 按鈕高 22：半徑不能超過一半 */
    padding: 0 {{space.2}}px;
    /* 不用 margin-left：Qt 會把它算進內容區，「收合」左邊就比箭頭右邊多出一截（左右不對稱）。
       和左邊控制項的距離改由功能區的版面間距負責（ribbon.py 加在收合鈕前面） */
}
QToolButton#RibbonCollapse:hover {
    background: {{glass.hover}};
}
QToolButton#RibbonCollapse:pressed {
    background: {{glass.pressed}};
    padding: 0 {{space.2}}px;  /* 不重複寫的話，按住時 Qt 會換一套內容區，文字往右跑 */
}
QScrollArea#RibbonStrip {
    background: transparent;
    border: none;
}
QToolButton#RibbonIconButton {
    background: transparent;
    border: none;
    border-radius: {{radius.sm}}px;
    padding: 0 {{space.2}}px;
}
QToolButton#RibbonIconButton:hover {
    background: {{glass.hover}};
}
QToolButton#RibbonIconButton:pressed {
    background: {{glass.pressed}};
}
QToolButton#RibbonIconButton::menu-indicator {
    image: none;
}
QScrollArea#RibbonStrip > QWidget > QWidget {
    background: transparent;
}
QToolButton#RibbonButton {
    background: transparent;
    border: none;
    border-radius: {{radius.sm}}px;
    padding: 0 {{space.2}}px;
    text-align: left;
}
QToolButton#RibbonButton:hover {
    background: {{glass.hover}};
}
QToolButton#RibbonButton:pressed {
    background: {{glass.pressed}};
}
QToolButton#RibbonButton:disabled {
    color: {{color.text-disabled}};
}
QToolButton#RibbonButton::menu-indicator {
    image: none;
    width: 0;
}
/* 「更多」分頁的 V 形箭頭是按鈕自己的圖示；Qt 預設的小三角形會多畫一個在文字左下角 */
QToolButton#RibbonTab::menu-indicator {
    image: none;
    width: 0;
}
QToolButton#RibbonButton[qcsMenu="true"] {
    padding-right: {{ribbon.menu-pad}}px;  /* 右邊的 V 形箭頭是按鈕自己畫的（RibbonButton.paintEvent） */
}
QToolButton#RibbonButton[qcsLarge="true"] {
    padding: 1px {{space.1}}px;
    font-size: {{font.size.sm}}px;  /* 大按鈕的字小一級：4 個中文字的按鈕才不會那麼寬 */
    text-align: center;
}
/* 大按鈕的樣式在上面、比 [qcsMenu] 晚出現，會把右邊的留白蓋回去：下拉的大按鈕要再寫一次，
   文字才不會壓到右邊自己畫的箭頭 */
QToolButton#RibbonButton[qcsLarge="true"][qcsMenu="true"] {
    padding-right: {{ribbon.menu-pad}}px;
}
QToolButton#RibbonButton[qcsVariant="primary"], QToolButton#RibbonButton[qcsVariant="primary"]:hover {
    background: {{color.accent}};
    color: {{color.on-accent}};
}
QToolButton#RibbonButton[qcsVariant="primary"]:pressed {
    background: {{color.accent-pressed}};
}
QToolButton#RibbonButton[qcsVariant="danger"], QToolButton#RibbonButton[qcsVariant="danger"]:hover {
    background: {{color.error}};
    color: {{color.on-error}};
}
QFrame#RibbonSeparator {
    background: {{glass.border}};
    border: none;
    max-width: 1px;
    margin: {{space.1}}px 0;
}
QLabel[qcsRole="ribbonGroupLabel"] {
    font-family: "{{font.sans}}", "{{font.cjk}}";
    color: {{color.text-muted}};
    font-size: {{font.size.sm}}px;
}

/* 取消（停止）鈕：和執行鈕同樣有底，但是紅色（沒有計算在跑時也保持紅底） */
QToolButton#ToolbarButton[qcsVariant="danger"],
QToolButton#ToolbarButton[qcsVariant="danger"]:hover {
    background: {{color.error}};
    color: {{color.on-error}};
}

/* 自製標題列：選單在左、檔名在中間、視窗按鈕在右 */
QWidget#TitleBar {
    background: transparent;
}
QToolButton#TitleButton {
    background: transparent;
    border: none;
    border-radius: {{control.radius.xs}}px;  /* 按鈕高 24：半徑不能超過一半，否則 Qt 會畫成方的 */
    min-width: {{title.button-width}}px;
    min-height: {{control.height.sm}}px;
    margin: 0 2px;
}
QToolButton#TitleButton:hover {
    background: {{glass.hover}};
}
QToolButton#TitleButton:pressed {
    background: {{glass.pressed}};
}
/* 圖形是畫的（qcs/gui/title_bar.py），滑過時的顏色要用屬性給，:hover 裡的 color 對它沒有作用 */
QToolButton#TitleButton[qcsTitleButton="close"] {
    qproperty-glyphHover: {{color.on-error}};
}
QToolButton#TitleButton[qcsTitleButton="close"]:hover {
    background: {{color.error}};
}

/* 標題列右邊那排方形小按鈕（選單、浮動、關閉）藏起來：分頁上自己有 ×。
   不能從旗標關掉，關掉後中央畫布的標題列會整條消失。 */
ads--CTitleBarButton {
    min-width: 0;
    max-width: 0;
    min-height: 0;
    max-height: 0;
    margin: 0;
    padding: 0;
    border: none;
}
/* 「開啟已關閉面板」選單由 TabOverflowWatcher 控制：結果區常駐，其他區域分頁溢出時顯示。 */
ads--CTitleBarButton#tabsMenuButton {
    min-width: {{control.height.md}}px;
    max-width: {{control.height.md}}px;
    min-height: {{control.height.sm}}px;
    max-height: {{control.height.sm}}px;
    border-radius: {{radius.sm}}px;
    /* 圖示換成和下拉選單同一個 ▾（跟著主題的淡色字）：QtAds 內建的是不跟主題的深灰三角形 */
    qproperty-icon: url("{{icon.chevron-down}}");
}
/* 這顆按鈕帶選單，Qt 會在右下角再畫一個「有選單」的小三角形，和圖示疊成兩個箭頭：不要畫 */
ads--CTitleBarButton#tabsMenuButton::menu-indicator {
    image: none;
    width: 0px;
}

/* 捲軸不顯示（滾輪、觸控板、鍵盤照常可以捲動） */
QScrollBar:vertical {
    width: 0;
    margin: 0;
}
QScrollBar:horizontal {
    height: 0;
    margin: 0;
}

/* 數字框的上下箭頭（設計審查第 6 點）：平常藏起來，畫面乾淨；滑過或有焦點時在右邊出現一顆小膠囊（⌃⌄），
   看得出可以按著調（滾輪、方向鍵、直接輸入照常可以改值）。位置一直保留著，出現時輸入區不會變窄、字不會跳。
   滑過用動態屬性 qcsHover（gui/widgets/field_state.py）：樣式表的 :hover 只看滑鼠是不是在那個小按鈕上。
   Qt 的狀態要寫在小元件後面（::up-button:focus）；寫成 QAbstractSpinBox:focus::up-button 會整個套錯 */
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {
    subcontrol-origin: border;
    subcontrol-position: center right;
    width: {{stepper.width}}px;
    height: {{stepper.half}}px;
    border: none;
    background: transparent;
    padding: 0;
}
/* 兩半都對齊垂直中線（一個往上長、一個往下長），字級改大、框變高時小膠囊仍在正中間 */
QAbstractSpinBox::up-button {
    margin: 0 {{stepper.inset}}px {{stepper.half}}px 0;
    border-top-left-radius: {{radius.xs}}px;
    border-top-right-radius: {{radius.xs}}px;
}
QAbstractSpinBox::down-button {
    margin: {{stepper.half}}px {{stepper.inset}}px 0 0;
    border-bottom-left-radius: {{radius.xs}}px;
    border-bottom-right-radius: {{radius.xs}}px;
}
QAbstractSpinBox::up-arrow, QAbstractSpinBox::down-arrow {
    width: 0;
    height: 0;
    image: none;
}
QAbstractSpinBox[qcsHover="true"]::up-button, QAbstractSpinBox[qcsHover="true"]::down-button,
QAbstractSpinBox::up-button:focus, QAbstractSpinBox::down-button:focus {
    background: {{color.stepper}};
}
QAbstractSpinBox[qcsHover="true"]::up-arrow, QAbstractSpinBox::up-arrow:focus {
    image: url("{{icon.stepper-up}}");
    width: {{stepper.arrow}}px;
    height: {{stepper.arrow}}px;
}
QAbstractSpinBox[qcsHover="true"]::down-arrow, QAbstractSpinBox::down-arrow:focus {
    image: url("{{icon.stepper-down}}");
    width: {{stepper.arrow}}px;
    height: {{stepper.arrow}}px;
}
/* 唯讀的數字框有焦點（選取、複製）也不出現 */
QAbstractSpinBox[readOnly="true"]::up-button, QAbstractSpinBox[readOnly="true"]::down-button {
    background: transparent;
}
QAbstractSpinBox[readOnly="true"]::up-arrow, QAbstractSpinBox[readOnly="true"]::down-arrow {
    image: none;
    width: 0;
    height: 0;
}

/* 圖表區（直方圖、狀態向量、布洛赫球）：圓角細框。顏色用 color.frame（預設同文字色）；
   圓角比外面的面板框小兩級（radius.sm）：巢狀的圓角如果和外框一樣大，四個角看起來不同心 */
QWidget[qcsRole="figure"] {
    background: transparent;
    border: 1px solid {{color.frame}};
    border-radius: {{radius.sm}}px;
}

/* 過期的圖表右下角的「上次執行結果」：和圖上的字一樣小，才放得進橫軸標籤下面的空白 */
QLabel#StaleBadge {
    font-size: {{font.size.xs}}px;
}

/* 滑過：外框深一階（中性色，不是強調色）。排除已選（分段按鈕維持強調色外框）與停用 */
QPushButton:hover:enabled:!checked {
    border-color: {{color.text-muted}};
}

/* ── 輸入框的狀態（設計審查第 3、4 點）──
   一般：見上面「輸入」一節；滑過：外框換成清楚的 color.input-border-hover、底色亮（暗）一點，
   看得出滑鼠在哪一格（排除焦點、唯讀）；焦點：2 px 焦點環；唯讀：底色較深、字用次要文字色、
   右邊一個鎖頭（可以選取複製，不能改）；錯誤：[qcsState="invalid"]，紅框＋右邊驚嘆號，原因由面板
   寫在欄位旁邊；停用：檔案最後那一節。同權重時後寫的贏，所以錯誤另外寫權重更高的滑過規則 */
QLineEdit:hover:enabled:!focus:!read-only, QSpinBox:hover:enabled:!focus,
QDoubleSpinBox:hover:enabled:!focus, QComboBox:hover:enabled:!focus {
    border-color: {{color.input-border-hover}};
    /* 只換底色：簡寫的 background 會連背景圖一起清掉，滑過時鎖頭、驚嘆號就不見了 */
    background-color: {{color.input-hover}};
}
QLineEdit:read-only, QAbstractSpinBox[readOnly="true"],
QSpinBox[readOnly="true"]:hover:enabled:!focus, QDoubleSpinBox[readOnly="true"]:hover:enabled:!focus {
    background-color: {{color.input-readonly}};
    border-color: {{color.input-readonly-border}};
    color: {{color.text-muted}};
}
/* 圖示是背景圖、貼齊外框右邊（圖檔右側留了空白）；右內距留給它，字不會跑到圖示底下 */
QLineEdit:read-only {
    background-image: url("{{icon.lock}}");
    background-position: center right;
    background-repeat: no-repeat;
    background-origin: border;
    padding-right: {{input.pad-icon}}px;
}
QLineEdit:read-only:focus, QAbstractSpinBox[readOnly="true"]:focus {
    border: 2px solid {{color.focus-ring}};
}
QLineEdit:read-only:focus {
    padding: {{input.pad-y.ring}}px {{input.pad-icon.ring}}px {{input.pad-y.ring}}px {{space.4.ring}}px;
}
QLineEdit[qcsState="invalid"], QAbstractSpinBox[qcsState="invalid"], QComboBox[qcsState="invalid"],
QLineEdit[qcsState="invalid"]:hover:enabled:!focus:!read-only,
QSpinBox[qcsState="invalid"]:hover:enabled:!focus,
QDoubleSpinBox[qcsState="invalid"]:hover:enabled:!focus,
QComboBox[qcsState="invalid"]:hover:enabled:!focus {
    border-color: {{color.error}};
}
QLineEdit[qcsState="invalid"] {
    background-image: url("{{icon.alert}}");
    background-position: center right;
    background-repeat: no-repeat;
    background-origin: border;
    padding-right: {{input.pad-icon}}px;
}
QLineEdit[qcsState="invalid"]:focus, QAbstractSpinBox[qcsState="invalid"]:focus,
QComboBox[qcsState="invalid"]:focus {
    border: 2px solid {{color.error}};
}
QLineEdit[qcsState="invalid"]:focus {
    padding: {{input.pad-y.ring}}px {{input.pad-icon.ring}}px {{input.pad-y.ring}}px {{space.4.ring}}px;
}
/* 數字框：鎖頭與驚嘆號畫在上下箭頭小膠囊的位置（右內距本來就留給小膠囊，字不會壓到）。
   唯讀沒有小膠囊，鎖頭一直在。錯誤的數字框滑過或有焦點時，小膠囊出現、驚嘆號移到它左邊
   （正在改錯的時候最需要看到錯誤）。字要停在驚嘆號左邊：數字框裡那個輸入區的文字邊距樣式表管不到，
   由主題引擎在數字框變成錯誤時加寬（stepper.alert-pad）；不分有沒有焦點，按下去或移過去時字不會動 */
QAbstractSpinBox[readOnly="true"] {
    background-image: url("{{icon.lock}}");
    background-position: center right;
    background-repeat: no-repeat;
    background-origin: border;
}
QAbstractSpinBox[qcsState="invalid"] {
    background-image: url("{{icon.alert}}");
    background-position: center right;
    background-repeat: no-repeat;
    background-origin: border;
}
QAbstractSpinBox[qcsState="invalid"][qcsHover="true"], QAbstractSpinBox[qcsState="invalid"]:focus {
    background-image: url("{{icon.alert-stepper}}");
}

/* 說明框：一個值「目前的設定下不會生效」的原因（例如用假後端時的 p₁、p₂、e，設計審查第 7 點）。
   不是錯誤，也不是可以略過的灰字。卡片裡有一條 `QFrame[qcsRole="card"] QLabel { background: transparent }`，
   優先度比單純的屬性選擇器高，所以卡片裡的版本另外寫一次 */
QLabel[qcsRole="notice"], QFrame[qcsRole="card"] QLabel[qcsRole="notice"] {
    background: {{color.accent-container}};
    color: {{color.on-accent-container}};
    border-radius: {{radius.md}}px;
    padding: {{space.2}}px {{space.3}}px;
}

/* ── 行內提示（InlineNotice，qcs/gui/widgets/inline_notice.py）：圖示＋標題＋一行說明 ──
   五種語氣 qcsTone＝info（提示）／success（成功）／warning（警告）／error（錯誤）／neutral（中性），
   底色、字色、圖示色是 notice.<語氣>.bg／text／icon 權杖（字對底色 4.5:1、圖示 3:1；高對比 7:1、4.5:1）。
   內距寫在外框的 padding（元件裡的版面配置邊界是 0）；圖示和文字的間距是圖示的 margin-right。
   舊的 QLabel[qcsRole="notice"] 說明框保留給樣式片段與外掛用，內建介面已改用這個元件 */
QFrame[qcsRole="inline-notice"] {
    border: none;
    border-radius: {{radius.md}}px;
    padding: {{space.2}}px {{space.3}}px;
}
/* 卡片裡也要透明：卡片有一條 QFrame[qcsRole="card"] QLabel，這裡的屬性選擇器多一個，優先度較高 */
QFrame[qcsRole="inline-notice"] QLabel[qcsRole="notice-title"],
QFrame[qcsRole="inline-notice"] QLabel[qcsRole="notice-text"] {
    background: transparent;
    border: none;
    padding: 0px;
}
QLabel[qcsRole="notice-title"] {
    font-weight: 600;
}
/* 圖示的高度由程式設成第一行文字的行高（圖片垂直置中＝和第一行對齊），這裡只管寬度。
   圖片寫在下面各語氣的規則，要用完整的 background 寫法（含 no-repeat、center）：Qt 不會把
   不同規則裡的 background-* 合併，分開寫的話圖片會上下重複貼 */
QLabel[qcsRole="notice-icon"] {
    border: none;
    min-width: {{notice.icon-size}}px;
    max-width: {{notice.icon-size}}px;
    margin-right: {{space.2}}px;
}
QFrame[qcsRole="inline-notice"][qcsTone="info"] {
    background: {{notice.info.bg}};
}
QFrame[qcsRole="inline-notice"][qcsTone="info"] QLabel {
    color: {{notice.info.text}};
}
QLabel[qcsRole="notice-icon"][qcsTone="info"] {
    background: transparent url("{{icon.notice-info}}") no-repeat center;
}
QFrame[qcsRole="inline-notice"][qcsTone="success"] {
    background: {{notice.success.bg}};
}
QFrame[qcsRole="inline-notice"][qcsTone="success"] QLabel {
    color: {{notice.success.text}};
}
QLabel[qcsRole="notice-icon"][qcsTone="success"] {
    background: transparent url("{{icon.notice-success}}") no-repeat center;
}
QFrame[qcsRole="inline-notice"][qcsTone="warning"] {
    background: {{notice.warning.bg}};
}
QFrame[qcsRole="inline-notice"][qcsTone="warning"] QLabel {
    color: {{notice.warning.text}};
}
QLabel[qcsRole="notice-icon"][qcsTone="warning"] {
    background: transparent url("{{icon.notice-warning}}") no-repeat center;
}
QFrame[qcsRole="inline-notice"][qcsTone="error"] {
    background: {{notice.error.bg}};
}
QFrame[qcsRole="inline-notice"][qcsTone="error"] QLabel {
    color: {{notice.error.text}};
}
QLabel[qcsRole="notice-icon"][qcsTone="error"] {
    background: transparent url("{{icon.notice-error}}") no-repeat center;
}
QFrame[qcsRole="inline-notice"][qcsTone="neutral"] {
    background: {{notice.neutral.bg}};
}
QFrame[qcsRole="inline-notice"][qcsTone="neutral"] QLabel {
    color: {{notice.neutral.text}};
}
QLabel[qcsRole="notice-icon"][qcsTone="neutral"] {
    background: transparent url("{{icon.notice-neutral}}") no-repeat center;
}

/* 圖例開關與資料系列使用相同的顏色，和強調色、閘色分開。 */
QCheckBox[qcsSeries="ideal"]::indicator:checked {
    background: {{chart.ideal}};
    border-color: {{chart.ideal}};
    image: url("{{icon.check-ideal}}");
}
QCheckBox[qcsSeries="noisy"]::indicator:checked {
    background: {{chart.noisy}};
    border-color: {{chart.noisy}};
    image: url("{{icon.check-noisy}}");
}
QCheckBox[qcsSeries="mitigated"]::indicator:checked {
    background: {{chart.mitigated}};
    border-color: {{chart.mitigated}};
    image: url("{{icon.check-mitigated}}");
}

/* 選單與面板標題：Medium 字重 */
QMenuBar::item, ads--CDockWidgetTab QLabel {
    font-weight: 500;
}

/* 程式碼編輯器：字型與字級依規格；捲軸要看得到（長程式碼的水平、垂直捲動） */
QPlainTextEdit[qcsRole="code"] {
    font-size: {{font.size.base}}px;
}
QPlainTextEdit[qcsRole="code"] QScrollBar:vertical {
    width: {{scrollbar.width-thin}}px;
}
QPlainTextEdit[qcsRole="code"] QScrollBar:horizontal {
    height: {{scrollbar.width-thin}}px;
}

/* 底部狀態列：左（電路結構）｜中（模擬摘要）｜右（版本與程式狀態），用細線分隔 */
QFrame#StatusSeparator {
    color: {{color.border-strong}};
    max-width: 1px;
}
QStatusBar QLabel, QLabel#TitleText {
    font-family: "{{font.sans}}", "{{font.cjk}}";
    font-size: {{font.size.sm}}px;
}
QLabel#RunSummary {
    font-family: "{{font.mono}}", "SF Mono", "JetBrains Mono", "Cascadia Mono", Consolas, monospace;
}

/* 鍵盤焦點外框（qcs/gui/widgets/focus_ring.py）：顏色與圓角從權杖來。外框是畫的、不是 border，所以焦點移來移去按鈕不會變大。
   內圈用文字色：深色主題的強調色和焦點色是同一個紫，強調色填滿的按鈕只畫焦點色會看不見 */
FocusRingToolButton {
    qproperty-focusRing: {{color.focus-ring}};
    qproperty-focusInner: {{color.text}};
    qproperty-focusRadius: {{radius.sm}};
}
/* 滑桿把手本身就是強調色：有焦點時邊改成文字色（邊的寬度不變，把手不會跳） */
QSlider::handle:horizontal:focus {
    border-color: {{color.text}};
}

/* ── 停用（一定放在檔案最後）──
   最上面的 `QWidget { color }` 對停用的元件也有效，所以以前下拉選單、輸入框、數字框、勾選框停用時
   和可用時一模一樣（例如選了假後端時雜訊面板的 p₁、p₂、e）。同權重時後寫的贏，放最後才蓋得過前面的
   滑過與一般樣式。有 objectName 的元件（#RibbonButton 等）權重較高，各自在自己那一節寫停用 */
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled,
QPlainTextEdit:disabled, QTextEdit:disabled {
    color: {{color.text-disabled}};
    border-color: {{color.border}};
}
QComboBox::down-arrow:disabled {
    image: url("{{icon.chevron-down-disabled}}");
}
QCheckBox:disabled, QRadioButton:disabled, QLabel:disabled, QToolButton:disabled {
    color: {{color.text-disabled}};
}
QCheckBox::indicator:disabled {
    border-color: {{color.border}};
}
QCheckBox::indicator:checked:disabled {
    background: {{color.text-disabled}};
    border-color: {{color.text-disabled}};
    image: url("{{icon.check-disabled}}");
}
