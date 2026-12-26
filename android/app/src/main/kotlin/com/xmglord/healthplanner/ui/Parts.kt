package com.xmglord.healthplanner.ui

import android.os.SystemClock
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.SheetValue
import androidx.compose.material3.Text
import androidx.compose.material3.rememberBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R

val ScreenPadding = PaddingValues(horizontal = 16.dp, vertical = 12.dp)

@Composable
fun Section(modifier: Modifier = Modifier, edge: Color? = null, content: @Composable ColumnScope.() -> Unit) = Card(
    modifier.fillMaxWidth(),
    shape = RoundedCornerShape(24.dp),
    colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
) {
    // The edge says whose card it is, in the colour of its meal.
    val marked = if (edge == null) Modifier else Modifier.drawBehind { drawRect(edge, size = Size(6.dp.toPx(), size.height)) }
    Column(marked.padding(16.dp), content = content)
}

private const val PLANNED = 0.35f

/** How much of a target is done, and faintly up to where the plan takes it. Past it, the track is full and [over] colours it. */
@Composable
fun Meter(value: Double, target: Double, modifier: Modifier = Modifier, height: Dp = 10.dp, over: Boolean = false, planned: Double = value) {
    val colors = MaterialTheme.colorScheme
    fun share(of: Double) = if (target > 0) (of / target).coerceIn(0.0, 1.0).toFloat() else 0f
    Box(modifier.fillMaxWidth().height(height).clip(CircleShape).background(colors.surfaceContainerHighest)) {
        if (planned > value) {
            Box(Modifier.fillMaxHeight().fillMaxWidth(share(planned)).clip(CircleShape).background(colors.primary.copy(alpha = PLANNED)))
        }
        Box(
            Modifier.fillMaxHeight().fillMaxWidth(share(value)).clip(CircleShape)
                .background(if (over) colors.tertiary else colors.primary),
        )
    }
}

@Composable
fun CardTitle(text: String, modifier: Modifier = Modifier) = Text(
    text,
    modifier.semantics { heading() },
    style = MaterialTheme.typography.titleMedium,
)

/** Tall enough for a thumb in a kitchen. */
@Composable
fun BigButton(text: String, modifier: Modifier = Modifier, enabled: Boolean = true, onClick: () -> Unit) =
    Button(onClick, modifier.fillMaxWidth().padding(top = 8.dp).heightIn(min = 54.dp), enabled) {
        Text(text, style = MaterialTheme.typography.titleMedium)
    }

/** The name of the screen, and the way to the account. */
@Composable
fun ScreenBar(title: String, onAccount: () -> Unit) = Row(
    Modifier.fillMaxWidth().padding(start = 20.dp, end = 8.dp, top = 4.dp),
    verticalAlignment = Alignment.CenterVertically,
) {
    Text(title, Modifier.weight(1f).semantics { heading() }, style = MaterialTheme.typography.titleLarge)
    AccountButton(onAccount)
}

@Composable
fun AccountButton(onAccount: () -> Unit) = IconButton(onAccount) {
    Icon(painterResource(R.drawable.ic_settings), stringResource(R.string.tab_account))
}

@Composable
fun Small(text: String, modifier: Modifier = Modifier, color: Color = MaterialTheme.colorScheme.onSurfaceVariant) =
    Text(text, modifier, style = MaterialTheme.typography.bodySmall, color = color)

@Composable
fun NumberField(
    value: String,
    onChange: (String) -> Unit,
    label: String,
    modifier: Modifier = Modifier,
    suffix: String? = null,
    hint: String? = null,
    enabled: Boolean = true,
    last: Boolean = false,
    wrong: Boolean = false,
) = OutlinedTextField(
    value = value,
    onValueChange = onChange,
    modifier = modifier,
    enabled = enabled,
    label = { Text(label) },
    suffix = suffix?.let { { Text(it) } },
    supportingText = hint?.let { { Text(it) } },
    isError = wrong || (value.isNotBlank() && value.typedNumber() == null),
    singleLine = true,
    keyboardOptions = KeyboardOptions(
        keyboardType = KeyboardType.Decimal,
        imeAction = if (last) ImeAction.Done else ImeAction.Next,
    ),
)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun Sheet(title: String, onClose: () -> Unit, content: @Composable ColumnScope.() -> Unit) = ModalBottomSheet(
    onDismissRequest = onClose,
    sheetState = rememberBottomSheetState(SheetValue.Hidden, setOf(SheetValue.Hidden, SheetValue.Expanded)),
) {
    val taps = LocalStrayTaps.current
    DisposableEffect(taps) { onDispose { taps.sheetClosed() } }
    SheetBody(title, content)
}

/** The second tap of a double tap on a sheet's button would land on what is under it. */
class StrayTaps {
    private var until = 0L

    fun sheetClosed() {
        until = SystemClock.uptimeMillis() + DOUBLE_TAP_MS
    }

    val guard = Modifier.pointerInput(this) {
        awaitPointerEventScope {
            while (true) {
                val event = awaitPointerEvent(PointerEventPass.Initial)
                if (SystemClock.uptimeMillis() < until) event.changes.forEach { it.consume() }
            }
        }
    }

    private companion object {
        const val DOUBLE_TAP_MS = 350L
    }
}

val LocalStrayTaps = staticCompositionLocalOf { StrayTaps() }

/** Apart from the sheet, which is a window of its own, so the tests can draw it. */
@Composable
fun SheetBody(title: String, content: @Composable ColumnScope.() -> Unit) = Column(
    Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).imePadding().navigationBarsPadding()
        .padding(start = 24.dp, end = 24.dp, bottom = 24.dp),
) {
    Text(title, Modifier.padding(bottom = 8.dp), style = MaterialTheme.typography.titleLarge)
    content()
}
