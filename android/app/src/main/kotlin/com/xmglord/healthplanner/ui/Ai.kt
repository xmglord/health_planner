package com.xmglord.healthplanner.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import com.xmglord.healthplanner.R

/*
 * Where a model takes part (requirements R9.41). The mint and the star are used for nothing else:
 * the button calls a model, and the tag says that what is beside it came from one.
 */

private val Mint = Color(0xFF7DF0CF)
private val DeepMint = Color(0xFF123F39)

@Composable
fun AiButton(text: String, modifier: Modifier = Modifier, enabled: Boolean = true, onClick: () -> Unit) = OutlinedButton(
    onClick,
    modifier.fillMaxWidth().padding(top = 8.dp).heightIn(min = 54.dp),
    enabled,
    border = BorderStroke(1.5.dp, Mint),
    colors = ButtonDefaults.outlinedButtonColors(containerColor = DeepMint, contentColor = Mint),
) {
    Icon(painterResource(R.drawable.ic_ai), stringResource(R.string.uses_ai), Modifier.size(18.dp))
    Spacer(Modifier.width(8.dp))
    Text(text, style = MaterialTheme.typography.titleMedium)
}

@Composable
fun AiTag(text: String, modifier: Modifier = Modifier) = Surface(
    modifier,
    shape = RoundedCornerShape(9.dp),
    color = DeepMint,
    contentColor = Mint,
    border = BorderStroke(1.5.dp, Mint),
) {
    Row(Modifier.padding(horizontal = 8.dp, vertical = 3.dp), Arrangement.spacedBy(6.dp), Alignment.CenterVertically) {
        Icon(painterResource(R.drawable.ic_ai), contentDescription = null, Modifier.size(14.dp))
        Text(text, style = MaterialTheme.typography.labelLarge)
    }
}
