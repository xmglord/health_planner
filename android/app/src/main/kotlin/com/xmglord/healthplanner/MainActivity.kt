package com.xmglord.healthplanner

import android.content.Intent
import android.graphics.Color
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import androidx.browser.customtabs.CustomTabsIntent
import androidx.compose.runtime.getValue
import androidx.core.net.toUri
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import com.xmglord.healthplanner.ui.PlannerApp
import com.xmglord.healthplanner.ui.PlannerTheme
import com.xmglord.healthplanner.ui.PlannerViewModel

class MainActivity : ComponentActivity() {
    private val model: PlannerViewModel by viewModels {
        val app = application as HealthPlannerApp
        viewModelFactory {
            initializer {
                PlannerViewModel(app.container) { url ->
                    val browser = CustomTabsIntent.Builder().build()
                    browser.intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK) // opened from the application
                    browser.launchUrl(app, url.toUri())
                }
            }
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Dark whatever the phone is set to, so the icons of its bars stay light.
        val bars = SystemBarStyle.dark(Color.TRANSPARENT)
        enableEdgeToEdge(bars, bars)
        if (savedInstanceState == null) handle(intent)
        setContent {
            val state by model.state.collectAsStateWithLifecycle()
            PlannerTheme { PlannerApp(state, model) }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handle(intent)
    }

    override fun onStart() {
        super.onStart()
        model.sync()
    }

    private fun handle(intent: Intent) {
        if (intent.action == Intent.ACTION_VIEW) intent.dataString?.let(model::finishSignIn)
    }
}
