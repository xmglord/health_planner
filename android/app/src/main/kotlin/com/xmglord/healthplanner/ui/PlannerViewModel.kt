package com.xmglord.healthplanner.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.xmglord.healthplanner.Container
import com.xmglord.healthplanner.api.AdjustLine
import com.xmglord.healthplanner.api.AdjustPlan
import com.xmglord.healthplanner.api.Amount
import com.xmglord.healthplanner.api.BodyFigures
import com.xmglord.healthplanner.api.ConfirmLine
import com.xmglord.healthplanner.api.ConfirmMeal
import com.xmglord.healthplanner.api.CorrectEntry
import com.xmglord.healthplanner.api.CorrectWeighIn
import com.xmglord.healthplanner.api.DayTypeName
import com.xmglord.healthplanner.api.Entry
import com.xmglord.healthplanner.api.IntakeItem
import com.xmglord.healthplanner.api.LogIntake
import com.xmglord.healthplanner.api.LogWeighIn
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.PrepareMeal
import com.xmglord.healthplanner.api.Purchase
import com.xmglord.healthplanner.api.ShoppingItem
import com.xmglord.healthplanner.api.UpdateDay
import com.xmglord.healthplanner.api.WeighIn
import com.xmglord.healthplanner.api.Write
import com.xmglord.healthplanner.auth.SignInException
import com.xmglord.healthplanner.data.Planner
import com.xmglord.healthplanner.data.dietDayOf
import java.io.IOException
import java.time.Instant
import java.time.LocalDate
import java.time.temporal.ChronoUnit
import java.util.UUID
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.launch

data class PlannerState(
    val planner: Planner? = null, // null until the phone's database answers
    val signedIn: Boolean = false,
    val syncing: Boolean = false,
    val signInFailed: Boolean = false,
    /** The diet day on this phone's clock, which moves on without a connection. */
    val today: LocalDate? = null,
)

class PlannerViewModel(
    private val container: Container,
    private val openBrowser: (String) -> Unit,
) : ViewModel(), PlannerActions {
    private val repository = container.repository
    private val signInFailed = MutableStateFlow(false)
    private val clock = flow {
        while (true) {
            emit(Instant.now())
            delay(MINUTE_MS)
        }
    }

    val state: StateFlow<PlannerState> = combine(
        repository.planner,
        container.session.signedIn,
        container.syncing,
        signInFailed,
        clock,
    ) { planner, signedIn, syncing, failed, now ->
        PlannerState(planner, signedIn, syncing, failed, planner.snapshot?.dietDayOf(now))
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(STOP_MS), PlannerState())

    private fun add(write: (key: String, at: Instant) -> Write) {
        val now = Instant.now().truncatedTo(ChronoUnit.SECONDS)
        viewModelScope.launch { repository.add(write(UUID.randomUUID().toString(), now)) }
    }

    override fun confirmMeal(day: LocalDate, meal: Meal, lines: List<ConfirmLine>) =
        add { key, at -> ConfirmMeal(key, at, day, meal, lines) }

    override fun prepareMeal(day: LocalDate, meal: Meal, lines: List<ConfirmLine>) =
        add { key, at -> PrepareMeal(key, at, day, meal, lines) }

    override fun adjustPlan(day: LocalDate, lines: List<AdjustLine>) =
        add { key, at -> AdjustPlan(key, at, day, lines) }

    override fun logFood(day: LocalDate, meal: Meal, item: IntakeItem) =
        add { key, at -> LogIntake(key, at, day, meal, listOf(item)) }

    override fun correctEntry(day: LocalDate, entryId: Int, replacement: IntakeItem?) =
        add { key, at -> CorrectEntry(key, at, day, entryId, replacement, remove = replacement == null) }

    override fun notEatenYet(day: LocalDate, entries: List<Entry>) {
        // What the server has not seen is dropped; the rest is taken back there.
        val (here, there) = entries.partition { it.pendingKey != null }
        here.mapNotNull { it.pendingKey }.distinct().forEach(::discard)
        for (e in there) add { key, at -> CorrectEntry(key, at, day, e.id, remove = true, stillPlanned = true) }
    }

    override fun weighIn(figures: BodyFigures) = add { key, at ->
        LogWeighIn(key, at, figures.weightKg, figures.fatPct, figures.musclePct, figures.visceralFat)
    }

    override fun correctWeighIn(day: LocalDate, weighIn: WeighIn, figures: BodyFigures?) {
        val pending = weighIn.pendingKey
        if (pending == null) {
            add { key, at -> CorrectWeighIn(key, at, day, weighIn.id, figures) }
        } else {
            // The server has not seen it: what waits is replaced, at its own moment.
            viewModelScope.launch { repository.correctPendingWeighIn(pending, figures, UUID.randomUUID().toString()) }
        }
    }

    override fun chooseWeighIn(day: LocalDate, id: Int) =
        add { key, at -> UpdateDay(key, at, day, countingWeighIn = id) }

    override fun setDayType(day: LocalDate, type: DayTypeName) =
        add { key, at -> UpdateDay(key, at, day, actualType = type) }

    override fun closeDay(day: LocalDate) = add { key, at -> UpdateDay(key, at, day, close = true) }

    override fun buy(productId: Int, amount: Amount) = add { key, at -> Purchase(key, at, productId, amount) }

    override fun hide(item: ShoppingItem) {
        viewModelScope.launch { repository.hide(item) }
    }

    override fun showHidden() {
        viewModelScope.launch { repository.showHidden() }
    }

    override fun discard(key: String) {
        viewModelScope.launch { repository.drop(key) }
    }

    override fun retry(key: String) {
        viewModelScope.launch { repository.retry(key) }
    }

    override fun sync() {
        if (container.session.signedIn.value) container.requestSync()
    }

    override fun signIn() {
        signInFailed.value = false
        openBrowser(container.session.begin())
    }

    /** The browser came back with this link. */
    fun finishSignIn(link: String) {
        viewModelScope.launch {
            signInFailed.value = try {
                container.session.finish(link)
                container.requestSync()
                false
            } catch (_: SignInException) {
                true
            } catch (_: IOException) {
                true
            }
        }
    }

    override fun signOut() {
        viewModelScope.launch {
            container.session.signOut()
            repository.forget()
        }
    }

    private companion object {
        const val MINUTE_MS = 60_000L
        const val STOP_MS = 5_000L
    }
}
