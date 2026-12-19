// Our own fixture for tests/test_testgen.py (not game code).
using System;
using UnityEngine;

public class Wallet : MonoBehaviour
{
    [SerializeField] private int m_Coins = 100;
    private int _gems;
    private float _musicVolume = 1f;
    public event Action OnCoinsChanged;

    public int Coins => m_Coins;

    public bool TrySpend(int amount)
    {
        if (m_Coins < amount) return false;
        m_Coins -= amount;
        OnCoinsChanged?.Invoke();
        return true;
    }
}
