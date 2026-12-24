package com.xmglord.healthplanner.auth

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import androidx.core.content.edit
import java.security.GeneralSecurityException
import java.security.KeyStore
import java.util.Base64
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import kotlinx.serialization.json.Json

/**
 * The credentials encrypted with a key that never leaves the phone's Keystore, so a copy of the
 * app's files is useless. If the key is lost, so is the sign-in, and the user signs in again.
 */
class KeystoreCredentials(context: Context) : CredentialStore {
    private val preferences = context.getSharedPreferences("credentials", Context.MODE_PRIVATE)

    override fun read(): Credentials {
        val stored = preferences.getString(FIELD, null) ?: return Credentials()
        return try {
            val (iv, sealed) = stored.split(":").map { Base64.getDecoder().decode(it) }
            val cipher = Cipher.getInstance(TRANSFORMATION)
            cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(TAG_BITS, iv))
            Json.decodeFromString(Credentials.serializer(), cipher.doFinal(sealed).decodeToString())
        } catch (_: GeneralSecurityException) {
            Credentials()
        }
    }

    override fun write(credentials: Credentials) {
        val cipher = Cipher.getInstance(TRANSFORMATION).apply { init(Cipher.ENCRYPT_MODE, key()) }
        val sealed = cipher.doFinal(Json.encodeToString(Credentials.serializer(), credentials).toByteArray())
        val encoder = Base64.getEncoder()
        preferences.edit { putString(FIELD, encoder.encodeToString(cipher.iv) + ":" + encoder.encodeToString(sealed)) }
    }

    private fun key(): SecretKey {
        val keystore = KeyStore.getInstance(PROVIDER).apply { load(null) }
        (keystore.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        val purposes = KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, PROVIDER).apply {
            init(
                KeyGenParameterSpec.Builder(ALIAS, purposes)
                    .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                    .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                    .setKeySize(256)
                    .build(),
            )
        }.generateKey()
    }

    private companion object {
        const val PROVIDER = "AndroidKeyStore"
        const val ALIAS = "credentials"
        const val FIELD = "sealed"
        const val TRANSFORMATION = "AES/GCM/NoPadding"
        const val TAG_BITS = 128
    }
}
