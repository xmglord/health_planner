package com.xmglord.healthplanner.ui

import android.net.Uri
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.xmglord.healthplanner.Container
import com.xmglord.healthplanner.api.AddProduct
import com.xmglord.healthplanner.api.AdjustLine
import com.xmglord.healthplanner.api.AdjustPlan
import com.xmglord.healthplanner.api.Amount
import com.xmglord.healthplanner.api.BodyFigures
import com.xmglord.healthplanner.api.CatalogItem
import com.xmglord.healthplanner.api.ConfirmLine
import com.xmglord.healthplanner.api.ChangeMeal
import com.xmglord.healthplanner.api.ConfirmMeal
import com.xmglord.healthplanner.api.CorrectEntry
import com.xmglord.healthplanner.api.CorrectWeighIn
import com.xmglord.healthplanner.api.DayTypeName
import com.xmglord.healthplanner.api.Eaten
import com.xmglord.healthplanner.api.Entry
import com.xmglord.healthplanner.api.FillDay
import com.xmglord.healthplanner.api.IntakeItem
import com.xmglord.healthplanner.api.LabelReading
import com.xmglord.healthplanner.api.LabelResult
import com.xmglord.healthplanner.api.LogIntake
import com.xmglord.healthplanner.api.LogWeighIn
import com.xmglord.healthplanner.api.Meal
import com.xmglord.healthplanner.api.NewProduct
import com.xmglord.healthplanner.api.PrepareMeal
import com.xmglord.healthplanner.api.OutReason
import com.xmglord.healthplanner.api.Purchase
import com.xmglord.healthplanner.api.Recount
import com.xmglord.healthplanner.api.RetireProduct
import com.xmglord.healthplanner.api.StockOut
import com.xmglord.healthplanner.api.ShoppingItem
import com.xmglord.healthplanner.api.UpdateDay
import com.xmglord.healthplanner.api.WeekResult
import com.xmglord.healthplanner.api.WeekSession
import com.xmglord.healthplanner.api.WeighIn
import com.xmglord.healthplanner.api.Write
import com.xmglord.healthplanner.auth.SignInException
import com.xmglord.healthplanner.auth.SignedOutException
import com.xmglord.healthplanner.data.Planner
import com.xmglord.healthplanner.data.WaitingLabel
import com.xmglord.healthplanner.data.dietDayOf
import java.io.IOException
import java.time.Instant
import java.time.LocalDate
import java.time.temporal.ChronoUnit
import java.util.UUID
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class PlannerState(
    val planner: Planner? = null, // null until the phone's database answers
    val signedIn: Boolean = false,
    val syncing: Boolean = false,
    val signInFailed: Boolean = false,
    /** The diet day on this phone's clock, which moves on without a connection. */
    val today: LocalDate? = null,
    /** The label being added, if one is. */
    val label: LabelState? = null,
    val waitingLabels: Int = 0,
    val training: TrainingState = TrainingState(),
    /** The week being planned, if one is. */
    val week: WeekState? = null,
    val fill: FillState? = null,
    /** A meal eaten out, while it is written down. */
    val eating: EatingState? = null,
    val diet: DietState = DietState(),
)

class PlannerViewModel(
    private val container: Container,
    private val openBrowser: (String) -> Unit,
) : ViewModel(), PlannerActions {
    private val repository = container.repository
    private val signInFailed = MutableStateFlow(false)
    private val photos = container.labelPhotos
    private val label = MutableStateFlow<LabelState?>(null)
    private var reading: Job? = null

    /** The photo behind the open form, and what was read of each: it goes only once it is saved. */
    private var current: WaitingLabel? = null
    private val readings = mutableMapOf<String, LabelReading>()
    private val desk = TrainingDesk(container, viewModelScope)
    override val training: TrainingActions = desk
    private val weekDesk = WeekDesk(container, viewModelScope)
    override val week: WeekActions = weekDesk
    private val eatingDesk = EatingDesk(container, viewModelScope, { state.value.today }) { state.value.planner?.snapshot }
    override val eating: EatingActions = eatingDesk
    private val dietDesk = DietDesk(container, viewModelScope)
    override val diet: DietActions = dietDesk
    private val fill = MutableStateFlow<FillState?>(null)
    private val clock = flow {
        while (true) {
            emit(Instant.now())
            delay(MINUTE_MS)
        }
    }

    private val planner = combine(
        repository.planner,
        container.session.signedIn,
        container.syncing,
        signInFailed,
        clock,
    ) { planner, signedIn, syncing, failed, now ->
        PlannerState(planner, signedIn, syncing, failed, planner.snapshot?.dietDayOf(now))
    }

    val state: StateFlow<PlannerState> = combine(
        planner,
        label,
        photos.waiting,
        desk.state,
        desk.notes,
    ) { state, label, waiting, training, notes ->
        state.copy(label = label, waitingLabels = waiting.size, training = training.against(state.planner?.fetchedAt).copy(notes = notes))
    }.combine(weekDesk.state) { state, week -> state.copy(week = week) }
        .combine(fill) { state, fill -> state.copy(fill = fill) }
        .combine(eatingDesk.state) { state, eating -> state.copy(eating = eating) }
        .combine(dietDesk.state) { state, diet -> state.copy(diet = diet) }
        .stateIn(viewModelScope, SharingStarted.WhileSubscribed(STOP_MS), PlannerState())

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

    override fun setDayType(day: LocalDate, type: DayTypeName, sessions: Map<LocalDate, List<WeekSession>>) {
        val ahead = state.value.today?.let { day > it } == true
        val retype = { key: String, at: Instant ->
            if (ahead) UpdateDay(key, at, day, plannedType = type) else UpdateDay(key, at, day, actualType = type)
        }
        // After the sessions, which give their day a type of their own.
        if (sessions.isEmpty()) add(retype) else desk.plan(sessions, retype)
    }

    override fun closeDay(day: LocalDate) = add { key, at -> UpdateDay(key, at, day, close = true) }

    override fun buy(productId: Int, amount: Amount) = add { key, at -> Purchase(key, at, productId, amount) }

    override fun recount(productId: Int, counted: Amount) = add { key, at -> Recount(key, at, productId, counted) }

    override fun stockOut(productId: Int, reason: OutReason, amount: Amount?) =
        add { key, at -> StockOut(key, at, productId, reason, amount) }

    override fun retire(productId: Int) = add { key, at -> RetireProduct(key, at, productId) }

    override fun fillDay(day: LocalDate) {
        fill.value = FillState(day)
        viewModelScope.launch {
            // What was just changed has to be on the server, which is the one that computes.
            val answer = try {
                repository.sync()
                when (val r = container.api.week(FillDay(day))) {
                    is WeekResult.Done -> FillState(day, r.value.ways)
                    is WeekResult.Refused -> FillState(day, problem = WeekProblem.of(r.error.code))
                }
            } catch (_: SignedOutException) {
                FillState(day, problem = WeekProblem.OFFLINE)
            } catch (_: IOException) {
                FillState(day, problem = WeekProblem.OFFLINE)
            }
            fill.update { if (it?.day == day) answer else it }
        }
    }

    override fun closeFill() {
        fill.value = null
    }

    override fun changeMeal(day: LocalDate, meal: Meal, change: MealChange) =
        add { key, at -> ChangeMeal(key, at, day, meal, change.removed, change.changed, change.added, change.outText) }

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

    override fun startLabel(day: LocalDate, meal: Meal?) {
        current = null
        label.value = LabelState(day, meal, LabelStep.Choose)
    }

    override fun photoTarget(): Uri = photos.target()

    override fun labelPhoto(photo: Uri) {
        // Android may have closed the app behind the camera: then the photo is for today.
        val at = label.value ?: LabelState(state.value.today ?: return, null, LabelStep.Choose)
        label.value = at.copy(step = LabelStep.Reading)
        reading = viewModelScope.launch {
            try {
                read(photos.keep(photo, at.day, at.meal))
            } catch (_: IOException) { // not a picture Android can open
                label.value = at.copy(step = LabelStep.Failed(LabelFailure.UNREADABLE))
            }
        }
    }

    override fun readLabel() {
        val next = current ?: photos.waiting.value.firstOrNull() ?: return
        reading = viewModelScope.launch { read(next) }
    }

    /** Closing the form by accident costs nothing: the photo waits, and is not read (nor paid) again. */
    private suspend fun read(photo: WaitingLabel) {
        fun show(step: LabelStep) {
            label.value = LabelState(photo.day, photo.meal, step)
        }
        current = photo
        readings[photo.file]?.let { return show(LabelStep.Form(it)) }
        show(LabelStep.Reading)
        try {
            when (val result = container.api.readLabel(photos.bytes(photo))) {
                is LabelResult.Read -> {
                    readings[photo.file] = result.reading
                    show(LabelStep.Form(result.reading))
                }
                is LabelResult.Refused -> {
                    val why = LabelFailure.of(result.code)
                    show(LabelStep.Failed(why))
                    if (why == LabelFailure.UNREADABLE) {
                        current = null
                        photos.drop(photo)
                    }
                }
            }
        } catch (_: SignedOutException) {
            show(LabelStep.Failed(LabelFailure.UNAVAILABLE))
        } catch (_: IOException) {
            show(LabelStep.Failed(LabelFailure.OFFLINE))
        }
    }

    override fun typeLabel() {
        label.value = label.value?.copy(step = LabelStep.Form(null))
    }

    override fun dropLabelPhoto() {
        val photo = current ?: photos.waiting.value.firstOrNull()
        closeLabel()
        if (photo != null) viewModelScope.launch { photos.drop(photo) }
    }

    override fun closeLabel() {
        reading?.cancel()
        current = null
        label.value = null
    }

    /** Read or typed, it is what the photo was for. */
    override fun addProduct(product: NewProduct, purchased: Amount?, eaten: Eaten?) {
        add { key, at -> AddProduct(key, at, product, purchased, eaten) }
        current?.let { viewModelScope.launch { photos.drop(it) } }
        closeLabel()
    }

    override fun useProduct(productId: Int, purchased: Amount?, eaten: Eaten?) {
        purchased?.let { buy(productId, it) }
        eaten?.let { logFood(it.day, it.meal, CatalogItem(productId, it.quantity, it.provenance, it.confidence)) }
        current?.let { viewModelScope.launch { photos.drop(it) } }
        closeLabel()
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
            photos.clear()
            container.trainingNotes.set(null)
            weekDesk.leave()
            eatingDesk.close()
        }
    }

    private companion object {
        const val MINUTE_MS = 60_000L
        const val STOP_MS = 5_000L
    }
}
